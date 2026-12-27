"""Puts one shop version live on this machine. GitHub Actions runs it on the server.

python3 scripts/deploy.py <commit>

Its output ends up in public logs, so never print a setting.
"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
ROLLBACK = "http://127.0.0.1:8001"
SECONDS_TO_GET_HEALTHY = 60
SECONDS_BETWEEN_TRIES = 2


class DeployFailed(Exception):
    pass


def deploy(version: str) -> str:
    """Returns the slot the version is live in."""
    if not re.fullmatch(r"[0-9a-f]{40}", version):
        raise DeployFailed("Give the full commit ID")

    # First, because a failed download must not cost us the last good version.
    docker("pull", "--quiet", f"{read_setting('SHOP_IMAGE')}:{version}")

    status, reply = ask_rollback("/deployments", {"version": version})
    if status != 201:
        raise DeployFailed(f"Rollback refused the deploy: {reply['detail']}")
    slot = reply["slot"]

    # Saved, so the same versions start again if the containers are ever recreated.
    save_setting(f"SHOP_{slot.upper()}_VERSION", version)
    docker("compose", "up", "-d", "--no-build", "--no-deps", f"shop-{slot}")
    make_live(reply["id"])
    return slot


def make_live(deployment_id: int) -> None:
    give_up_at = time.monotonic() + SECONDS_TO_GET_HEALTHY
    while True:
        status, reply = ask_rollback(f"/deployments/{deployment_id}/ready")
        if status == 200:
            return
        # 502 means the shop is still starting, or visitors could not be switched.
        if status != 502 or time.monotonic() > give_up_at:
            raise DeployFailed(f"The new version did not go live: {reply['detail']}")
        time.sleep(SECONDS_BETWEEN_TRIES)


def ask_rollback(path: str, body: dict | None = None) -> tuple[int, dict]:
    headers = {
        "Authorization": f"Bearer {read_setting('DEPLOY_KEY')}",
        "Content-Type": "application/json",
    }
    data = json.dumps(body or {}).encode()
    try:
        with urlopen(Request(ROLLBACK + path, data, headers), timeout=30) as reply:
            return reply.status, json.load(reply)
    except HTTPError as error:
        return error.code, {"detail": error.read().decode()}
    except (URLError, OSError) as error:
        raise DeployFailed(f"Rollback did not answer: {error}") from error


def docker(*args: str) -> None:
    try:
        subprocess.run(["docker", *args], cwd=ROOT, check=True)
    except subprocess.CalledProcessError as error:
        raise DeployFailed(f"docker {args[0]} failed") from error


def read_setting(name: str) -> str:
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{name}="):
            return line.removeprefix(f"{name}=")
    raise DeployFailed(f"{name} is missing in .env")


def save_setting(name: str, value: str) -> None:
    read_setting(name)  # it must already be there
    text = ENV_FILE.read_text(encoding="utf-8")
    text = re.sub(rf"^{name}=.*$", f"{name}={value}", text, flags=re.MULTILINE)
    # Replaced in one go, so a crash can't leave half a file. Only root may read it.
    new_file = ENV_FILE.with_suffix(".new")
    new_file.touch(mode=0o600)
    new_file.write_text(text, encoding="utf-8")
    os.replace(new_file, ENV_FILE)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python3 scripts/deploy.py <commit>")
    version = sys.argv[1]
    try:
        slot = deploy(version)
    except DeployFailed as error:
        raise SystemExit(f"Not deployed. {error}") from error
    print(f"{version} is live in slot {slot}")
    # Old images would fill the small disk. Images of both slots are in use, so they stay.
    subprocess.run(["docker", "image", "prune", "--all", "--force"], capture_output=True)


if __name__ == "__main__":
    main()
