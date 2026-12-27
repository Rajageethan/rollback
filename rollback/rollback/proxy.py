"""Switches visitors between the two shops, by changing the small file the proxy reads.

By hand: python -m rollback.proxy      shows the live slot
         python -m rollback.proxy b    switches visitors to shop-b
"""

import argparse
import threading

import httpx2

from rollback.config import settings

SHOPS = {"a": "shop-a:8000", "b": "shop-b:8000"}

client = httpx2.Client(timeout=5)

# Hold this for a whole deploy or rollback, so the two can't happen at the same moment.
switch_lock = threading.Lock()


def live_slot() -> str | None:
    """The slot visitors are sent to, or None if the file is missing."""
    try:
        return settings.live_slot_file.read_text()
    except FileNotFoundError:
        return None


def switch_to(slot: str) -> None:
    # Replaced in one go, so the proxy never reads half a file.
    new_file = settings.live_slot_file.with_suffix(".new")
    new_file.write_text(slot)
    new_file.replace(settings.live_slot_file)


def shop_is_healthy(slot: str) -> bool:
    try:
        return client.get(f"http://{SHOPS[slot]}/health").is_success
    except httpx2.HTTPError:
        return False


def shop_version(slot: str) -> str | None:
    """The version running in a slot, or None if the shop is not healthy."""
    try:
        return client.get(f"http://{SHOPS[slot]}/health").raise_for_status().json()["version"]
    except (httpx2.HTTPError, ValueError, KeyError):
        return None


def main(args: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m rollback.proxy")
    parser.add_argument("slot", nargs="?", choices=SHOPS, help="leave out to show the live slot")
    slot = parser.parse_args(args).slot

    if slot and not shop_is_healthy(slot):
        raise SystemExit(f"shop-{slot} is not healthy, so visitors were not switched")
    try:
        if slot:
            switch_to(slot)
        print(live_slot())
    except OSError as error:
        raise SystemExit(f"Visitors were not switched: {error}") from error


if __name__ == "__main__":
    main()
