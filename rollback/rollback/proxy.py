"""Asks the proxy which shop is live, and switches visitors between the two.

By hand: python -m rollback.proxy      shows the live slot
         python -m rollback.proxy b    switches visitors to shop-b
"""

import argparse
import threading

import httpx2

from rollback.config import settings

SHOPS = {"a": "shop-a:8000", "b": "shop-b:8000"}
# "shop" is the @id given to the proxy's visitor rule in proxy/caddy.json.
UPSTREAMS_URL = f"{settings.proxy_admin_url}/id/shop/upstreams"

client = httpx2.Client(timeout=5)

# Hold this for a whole deploy or rollback, so the two can't happen at the same moment.
switch_lock = threading.Lock()


def live_slot() -> str:
    response = client.get(UPSTREAMS_URL).raise_for_status()
    address = response.json()[0]["dial"]
    return next(slot for slot, shop in SHOPS.items() if shop == address)


def switch_to(slot: str) -> None:
    client.patch(UPSTREAMS_URL, json=[{"dial": SHOPS[slot]}]).raise_for_status()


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
    except httpx2.HTTPError as error:
        # A slow proxy may still act on the request after we stop waiting.
        raise SystemExit(
            f"The proxy did not confirm: {error}\nRun again with no slot to see which shop is live"
        ) from error


if __name__ == "__main__":
    main()
