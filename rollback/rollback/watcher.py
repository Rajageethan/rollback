"""Watches the live shop and rolls back a bad release."""

import json
import logging
import threading
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rollback import db, proxy
from rollback.config import settings
from rollback.rules import Action, decide, is_failing

SECONDS_BETWEEN_CHECKS = 2
OLD_VERSION_FAILED = "The last good version then failed too"

logger = logging.getLogger(__name__)


@dataclass
class ShopRequest:
    time: datetime
    failed: bool
    error: str


class LogReader:
    """Reads the lines added to a log file since the last read."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.position = 0

    def read_new(self) -> list[dict]:
        if not self.path.exists():
            return []
        if self.path.stat().st_size < self.position:
            self.position = 0  # the file was cleared
        with open(self.path, "rb") as file:
            file.seek(self.position)
            data = file.read()
        # The shop may be halfway through writing the last line. Leave it for next time.
        complete = data[: data.rfind(b"\n") + 1]
        self.position += len(complete)

        entries = []
        for line in complete.splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
        return entries


class Watcher:
    def __init__(self) -> None:
        self.stop = threading.Event()
        self.watching: tuple | None = None

    def run(self) -> None:
        while not self.stop.wait(SECONDS_BETWEEN_CHECKS):
            try:
                self.check()
            except Exception:
                logger.exception("A watcher check crashed. Trying again soon.")

    def check(self, now: datetime | None = None) -> None:
        with proxy.switch_lock:
            live = db.live_deployment()
            if live is None:
                return
            now = now or datetime.now(UTC)
            if self.watching != (live["id"], live["live_at"]):
                self._start_watching(live)
            self._point_proxy_at(live["slot"])
            self._read_log(live, now)
            self._check_health(live, now)
            self._act(live, now)

    def _start_watching(self, live: dict) -> None:
        self.watching = (live["id"], live["live_at"])
        self.live_at = datetime.fromisoformat(live["live_at"])
        self.log = LogReader(settings.shop_log_dir / f"{live['slot']}.log")
        self.requests: list[ShopRequest] = []
        self.visits = 0
        self.watch_ends: datetime | None = None  # not known until there are enough visits
        self.health_failures: list[datetime] = []

    def _point_proxy_at(self, slot: str) -> None:
        try:
            if proxy.live_slot() != slot:
                proxy.switch_to(slot)
                logger.warning("Visitors switched to shop-%s", slot)
        except Exception as error:
            # A failed switch must not stop us noticing a broken shop.
            logger.warning("Visitors could not be switched. Trying again soon: %r", error)

    def _read_log(self, live: dict, now: datetime) -> None:
        for entry in self.log.read_new():
            try:
                if entry["version"] != live["version"] or entry["path"] == "/health":
                    continue
                request = ShopRequest(
                    time=datetime.fromisoformat(entry["time"]),
                    failed=entry["status"] >= 500,
                    error=entry.get("error", f"status {entry['status']} with no traceback"),
                )
                if request.time < self.live_at:
                    continue
                self.requests.append(request)
                # Bots on the internet get 404s. Those say nothing about the shop.
                self.visits += entry["status"] < 400
                if self.watch_ends is None and self.visits >= settings.min_visits:
                    self.watch_ends = request.time + timedelta(seconds=settings.watch_seconds)
            except (KeyError, TypeError, ValueError):
                continue  # not a line about a request
        window_start = now - timedelta(seconds=settings.window_seconds)
        self.requests = [r for r in self.requests if r.time >= window_start]

    def _check_health(self, live: dict, now: datetime) -> None:
        if proxy.shop_is_healthy(live["slot"]):
            self.health_failures.clear()
        else:
            self.health_failures.append(now)

    def _act(self, live: dict, now: datetime) -> None:
        failed = [r for r in self.requests if r.failed]
        failing = is_failing(len(self.requests), len(failed), len(self.health_failures))
        # Three slow health checks can outlast the watch period, so go by when they started failing.
        problem_began = self.health_failures[0] if self.health_failures else now
        in_watch_period = live["status"] == "watching" and (
            self.watch_ends is None or problem_began < self.watch_ends
        )
        incident = db.get_open_incident()
        last_good = db.last_good()

        action = decide(failing, incident is not None, in_watch_period, last_good is not None)

        if action == Action.NOTHING:
            if live["status"] == "watching" and not in_watch_period and not incident:
                db.mark_good(live["id"])
        elif incident:
            old_version_failed = incident["deployment_id"] != live["id"]
            if old_version_failed and OLD_VERSION_FAILED not in incident["reason"]:
                db.call_owner(incident["id"], OLD_VERSION_FAILED)
        else:
            if len(self.health_failures) >= settings.max_health_failures:
                reason = f"{len(self.health_failures)} health checks in a row failed"
            else:
                reason = (
                    f"{len(failed)} of {len(self.requests)} requests failed "
                    f"in the last {settings.window_seconds} seconds"
                )
            errors = Counter(r.error for r in failed)
            db.open_incident(
                live,
                reason,
                error=errors.most_common(1)[0][0] if errors else "health check failed",
                first_error_at=min([r.time for r in failed] + self.health_failures),
                now=now,
                roll_back_to=last_good if action == Action.ROLL_BACK else None,
            )
            logger.warning("Incident on %s: %s. Action: %s", live["version"], reason, action)
            # Saved first, then switched. If the switch fails, every later check tries again.
            if action == Action.ROLL_BACK:
                self._point_proxy_at(last_good["slot"])
