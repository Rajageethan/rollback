import json
from datetime import UTC, datetime, timedelta

import pytest

from rollback import db
from rollback.watcher import LogReader, Watcher

START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def after(seconds):
    return START + timedelta(seconds=seconds)


def write_log(folder, slot, *entries):
    with open(folder / f"{slot}.log", "a", encoding="utf-8") as file:
        for entry in entries:
            file.write(json.dumps(entry) + "\n")


def request(version, seconds, status=200, path="/orders", error=None):
    entry = {"time": after(seconds).isoformat(), "version": version, "path": path, "status": status}
    return entry | ({"error": error} if error else {})


def crashes(version, seconds, count=5):
    return [request(version, seconds, 500, error="KeyError: 'price'") for _ in range(count)]


def visits(version, seconds, count=20):
    return [request(version, seconds) for _ in range(count)]


def deploy(version, seconds):
    deployment = db.start_deployment(version)
    db.go_live(deployment["id"], after(seconds))
    return deployment["id"]


@pytest.fixture
def two_versions(shops):
    """v1 is good in slot a. v2 went live in slot b at START and is being watched."""
    db.mark_good(deploy("v1", -1000))
    deploy("v2", 0)
    shops.live = "b"
    return shops


def status_of(version):
    with db.connect() as conn:
        query = "SELECT status FROM deployments WHERE version = ?"
        return conn.execute(query, [version]).fetchone()["status"]


def test_reader_waits_for_the_end_of_a_line(tmp_path):
    path = tmp_path / "a.log"
    reader = LogReader(path)
    assert reader.read_new() == []
    path.write_text('{"n": 1}\n{"n": ')
    assert reader.read_new() == [{"n": 1}]
    with open(path, "a") as file:
        file.write("2}\n")
    assert reader.read_new() == [{"n": 2}]


def test_reader_skips_bad_lines_and_survives_a_cleared_file(tmp_path):
    path = tmp_path / "a.log"
    reader = LogReader(path)
    path.write_bytes(b'not json\n[1]\n\xff\n{"n": 1}\n')
    assert reader.read_new() == [{"n": 1}]
    path.write_text('{"n": 2}\n')
    assert reader.read_new() == [{"n": 2}]


def test_nothing_deployed_yet(shops):
    Watcher().check(START)
    assert db.list_incidents() == []


def test_failing_new_version_is_rolled_back(two_versions, tmp_path):
    other = request("v2", 3, 500, error="ValueError: rare")
    write_log(tmp_path, "b", other, *crashes("v2", 5))
    Watcher().check(after(6))

    assert two_versions.live == "a"
    assert db.live_deployment()["version"] == "v1"
    assert status_of("v2") == "rolled_back"
    [incident] = db.list_incidents()
    assert incident["version"] == "v2"
    assert incident["status"] == "investigating"
    assert incident["error"] == "KeyError: 'price'"
    assert incident["reason"] == "6 of 6 requests failed in the last 60 seconds"
    assert incident["first_error_at"] == after(3).isoformat()
    assert incident["rolled_back_at"] == after(6).isoformat()


@pytest.mark.parametrize(
    "entries",
    [
        crashes("v2", 5, count=4),
        crashes("v1", 5),  # another version
        crashes("v2", -1),  # before it went live
        [request("v2", 5, 404) for _ in range(9)],  # the visitor's mistake
        [request("v2", 5, 500, path="/health") for _ in range(9)],
        [{"time": "bad", "version": "v2", "path": "/", "status": 500}] * 9,
        [{"time": "2026-01-01T12:00:05", "version": "v2", "path": "/", "status": 500}] * 9,
        [{"version": "v2"}] * 9,
    ],
)
def test_lines_that_must_not_cause_a_rollback(two_versions, tmp_path, entries):
    write_log(tmp_path, "b", *entries)
    Watcher().check(after(6))
    assert two_versions.live == "b"
    assert db.list_incidents() == []


def test_health_lines_do_not_hide_errors(two_versions, tmp_path):
    write_log(tmp_path, "b", *[request("v2", 5, path="/health") for _ in range(100)])
    write_log(tmp_path, "b", *crashes("v2", 5))
    Watcher().check(after(6))
    assert two_versions.live == "a"


def test_old_errors_stop_counting(two_versions, tmp_path):
    watcher = Watcher()
    write_log(tmp_path, "b", *crashes("v2", 5, count=4))
    watcher.check(after(6))
    write_log(tmp_path, "b", *crashes("v2", 66, count=4))
    watcher.check(after(67))
    assert db.list_incidents() == []


def test_stopped_shop_is_rolled_back_after_three_checks(two_versions):
    two_versions.versions["b"] = None
    watcher = Watcher()
    watcher.check(after(2))
    watcher.check(after(4))
    assert two_versions.live == "b"
    watcher.check(after(6))
    assert two_versions.live == "a"
    [incident] = db.list_incidents()
    assert incident["error"] == "health check failed"
    assert incident["first_error_at"] == after(2).isoformat()


def test_one_good_health_check_resets_the_count(two_versions):
    watcher = Watcher()
    for seconds, version in enumerate([None, None, "v2", None, None]):
        two_versions.versions["b"] = version
        watcher.check(after(seconds))
    assert two_versions.live == "b"


def test_version_becomes_good_ten_minutes_after_20_visits(two_versions, tmp_path):
    watcher = Watcher()
    write_log(tmp_path, "b", *visits("v2", 30, count=19), *visits("v2", 50))
    watcher.check(after(649))
    assert status_of("v2") == "watching"
    watcher.check(after(650))
    assert status_of("v2") == "good"


@pytest.mark.parametrize(
    "entries",
    [
        [],
        visits("v2", 5, count=19),
        visits("v1", 5),
        [request("v2", 5, 404) for _ in range(50)],  # bots looking for other websites
        [request("v2", 5, path="/health") for _ in range(50)],
    ],
)
def test_version_without_enough_visits_is_never_good(two_versions, tmp_path, entries):
    write_log(tmp_path, "b", *entries)
    Watcher().check(after(100_000))
    assert status_of("v2") == "watching"


def test_quiet_version_that_crashes_hours_later_is_rolled_back(two_versions, tmp_path):
    watcher = Watcher()
    watcher.check(after(9000))
    write_log(tmp_path, "b", *visits("v2", 9001))
    watcher.check(after(9002))
    write_log(tmp_path, "b", *crashes("v2", 9005, count=9))
    watcher.check(after(9006))
    assert two_versions.live == "a"


def test_restarted_watcher_still_knows_the_visits(two_versions, tmp_path):
    write_log(tmp_path, "b", *visits("v2", 5))
    Watcher().check(after(6))
    Watcher().check(after(605))
    assert status_of("v2") == "good"


def test_shop_that_stops_just_before_the_watch_period_ends_is_rolled_back(two_versions, tmp_path):
    write_log(tmp_path, "b", *visits("v2", 0))
    two_versions.versions["b"] = None
    watcher = Watcher()
    for seconds in (595, 605, 615):
        watcher.check(after(seconds))
    assert two_versions.live == "a"


def test_late_failure_calls_the_owner_without_switching(two_versions, tmp_path):
    write_log(tmp_path, "b", *visits("v2", 5), *crashes("v2", 700))
    Watcher().check(after(701))
    assert two_versions.live == "b"
    [incident] = db.list_incidents()
    assert incident["rolled_back_at"] is None
    assert incident["status"] == "needs_owner"


def test_first_version_has_nothing_to_go_back_to(shops, tmp_path):
    deploy("v1", 0)
    write_log(tmp_path, "a", *crashes("v1", 5))
    Watcher().check(after(6))
    assert shops.live == "a"
    assert len(db.list_incidents()) == 1


def test_never_switches_back_and_forth(two_versions, tmp_path):
    watcher = Watcher()
    write_log(tmp_path, "b", *crashes("v2", 5))
    watcher.check(after(6))
    write_log(tmp_path, "a", *crashes("v1", 10))
    watcher.check(after(11))
    watcher.check(after(13))
    assert two_versions.live == "a"
    [incident] = db.list_incidents()
    assert incident["reason"].count("The last good version then failed too") == 1
    assert incident["status"] == "needs_owner"


def test_rollback_is_retried_until_the_switch_works(two_versions, tmp_path):
    watcher = Watcher()
    two_versions.switching_fails = True
    write_log(tmp_path, "b", *crashes("v2", 5))
    watcher.check(after(6))
    assert two_versions.live == "b"
    assert db.live_deployment()["version"] == "v1"
    two_versions.switching_fails = False
    watcher.check(after(8))
    assert two_versions.live == "a"


@pytest.mark.parametrize("wrong", ["a", None, ""])
def test_wrong_or_missing_live_slot_is_put_back(two_versions, wrong):
    two_versions.live = wrong
    Watcher().check(after(2))
    assert two_versions.live == "b"


def test_restarted_watcher_reaches_the_same_decision(two_versions, tmp_path):
    write_log(tmp_path, "b", *crashes("v2", 5, count=3))
    Watcher().check(after(6))
    write_log(tmp_path, "b", *crashes("v2", 7, count=2))
    Watcher().check(after(8))
    assert two_versions.live == "a"


def test_loop_survives_a_crashed_pass(monkeypatch):
    watcher = Watcher()
    passes = []

    def check():
        passes.append(1)
        if len(passes) == 2:
            watcher.stop.set()
        raise RuntimeError("boom")

    monkeypatch.setattr(watcher, "check", check)
    monkeypatch.setattr("rollback.watcher.SECONDS_BETWEEN_CHECKS", 0)
    watcher.run()
    assert len(passes) == 2
