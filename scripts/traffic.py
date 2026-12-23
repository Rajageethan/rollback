"""Sends steady traffic to the shop, so errors have a chance to show up.

python scripts/traffic.py 60                      about 10 requests a second for 60 seconds
python scripts/traffic.py 60 http://1.2.3.4       the same, to the shop on a server
"""

import json
import sys
import time
from collections import Counter
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

SHOP = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8000"


def send(number: int) -> str:
    """Every second request is an order. Returns the reply's status."""
    if number % 2:
        request = Request(f"{SHOP}/products")
    else:
        order = json.dumps({"product_id": 1, "quantity": 2}).encode()
        headers = {"Content-Type": "application/json"}
        request = Request(f"{SHOP}/orders", data=order, headers=headers)
    try:
        with urlopen(request, timeout=5) as reply:
            return str(reply.status)
    except HTTPError as error:
        return str(error.code)
    except (URLError, OSError):
        return "no answer"


def main() -> None:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 60
    end = time.monotonic() + seconds
    results = Counter()
    while time.monotonic() < end:
        results[send(results.total())] += 1
        time.sleep(0.1)
    for status, count in sorted(results.items()):
        print(f"{status}: {count}")


if __name__ == "__main__":
    main()
