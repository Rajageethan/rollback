"""The deploy script, with a fake Rollback and a fake Docker. Run: uvx pytest scripts"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import deploy
import pytest

NEW = "a" * 40
SETTINGS = """# A comment
SHOP_A_VERSION=dev
SHOP_B_VERSION=old
SHOP_IMAGE=registry.test/shop
DEPLOY_KEY=secret-deploy
OWNER_KEY=secret-owner
LLM_BASE_URL=https://llm.test/v1?a=b
"""


class FakeRollback:
    """Gives the prepared replies in order. The last one repeats."""

    def __init__(self, events):
        self.events = events
        self.start = (201, {"id": 7, "slot": "b"})
        self.ready = [(200, {"status": "watching"})]
        self.keys = set()

    def answer(self, path, key, body):
        self.events.append(path)
        self.keys.add(key)
        if path == "/deployments":
            assert body == {"version": NEW}
            return self.start
        return self.ready.pop(0) if len(self.ready) > 1 else self.ready[0]


@pytest.fixture
def events():
    """Everything that happened, in order."""
    return []


@pytest.fixture
def rollback(events, monkeypatch):
    fake = FakeRollback(events)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status, reply = fake.answer(self.path, self.headers["Authorization"], body)
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=[0.01], daemon=True).start()
    monkeypatch.setattr(deploy, "ROLLBACK", f"http://127.0.0.1:{server.server_port}")
    yield fake
    server.shutdown()
    server.server_close()


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    file = tmp_path / ".env"
    file.write_text(SETTINGS, encoding="utf-8")
    monkeypatch.setattr(deploy, "ENV_FILE", file)
    monkeypatch.setattr(deploy, "SECONDS_BETWEEN_TRIES", 0.01)
    return file


@pytest.fixture
def docker(events, env_file, monkeypatch):
    """Remembers each command, and what .env said when a shop was started."""
    broken = set()

    def run(command, check=False, **options):
        assert command[0] == "docker"
        events.append(" ".join(command[1:]))
        if command[1] == "compose":
            events.append(env_file.read_text(encoding="utf-8").splitlines()[2])
        if check and command[1] in broken:
            raise deploy.subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(deploy.subprocess, "run", run)
    return broken


def test_a_normal_deploy_in_order(rollback, docker, events):
    assert deploy.deploy(NEW) == "b"
    assert events == [
        f"pull --quiet registry.test/shop:{NEW}",
        "/deployments",
        "compose up -d --no-build --no-deps shop-b",
        f"SHOP_B_VERSION={NEW}",
        "/deployments/7/ready",
    ]
    assert rollback.keys == {"Bearer secret-deploy"}


def test_only_the_version_of_that_slot_changes_in_env(rollback, docker, env_file):
    deploy.deploy(NEW)
    expected = SETTINGS.replace("SHOP_B_VERSION=old", f"SHOP_B_VERSION={NEW}")
    assert env_file.read_text(encoding="utf-8") == expected
    assert [file.name for file in env_file.parent.iterdir()] == [".env"]


@pytest.mark.parametrize("version", ["", "main", "a" * 39, "a" * 41, "A" * 40, NEW + "\n", "$(id)"])
def test_only_a_full_commit_is_accepted(rollback, docker, events, version):
    with pytest.raises(deploy.DeployFailed, match="full commit"):
        deploy.deploy(version)
    assert events == []


def test_failed_download_never_asks_for_a_slot(rollback, docker, events):
    docker.add("pull")
    with pytest.raises(deploy.DeployFailed, match="docker pull failed"):
        deploy.deploy(NEW)
    assert "/deployments" not in events


@pytest.mark.parametrize("status", [401, 409, 500])
def test_refused_deploy_starts_nothing(rollback, docker, events, env_file, status):
    rollback.start = (status, {"detail": "v1 is still being watched"})
    with pytest.raises(deploy.DeployFailed, match="v1 is still being watched"):
        deploy.deploy(NEW)
    assert events[-1] == "/deployments"
    assert env_file.read_text(encoding="utf-8") == SETTINGS


def test_waits_for_a_slow_shop(rollback, docker, events):
    rollback.ready = [(502, {"detail": "not healthy"})] * 3 + [(200, {})]
    deploy.deploy(NEW)
    assert events.count("/deployments/7/ready") == 4


def test_gives_up_on_a_shop_that_never_gets_healthy(rollback, docker, monkeypatch):
    monkeypatch.setattr(deploy, "SECONDS_TO_GET_HEALTHY", 0.1)
    rollback.ready = [(502, {"detail": "shop-b is not healthy"})]
    with pytest.raises(deploy.DeployFailed, match="shop-b is not healthy"):
        deploy.deploy(NEW)


def test_an_incident_during_the_deploy_stops_it_at_once(rollback, docker, events):
    rollback.ready = [(409, {"detail": "An incident is open"})]
    with pytest.raises(deploy.DeployFailed, match="An incident is open"):
        deploy.deploy(NEW)
    assert events.count("/deployments/7/ready") == 1


def test_rollback_is_down(docker, monkeypatch):
    monkeypatch.setattr(deploy, "ROLLBACK", "http://127.0.0.1:1")
    with pytest.raises(deploy.DeployFailed, match="Rollback did not answer"):
        deploy.deploy(NEW)


def test_missing_setting_stops_before_anything_happens(rollback, docker, events, env_file):
    env_file.write_text("DEPLOY_KEY=x\n", encoding="utf-8")
    with pytest.raises(deploy.DeployFailed, match="SHOP_IMAGE is missing"):
        deploy.deploy(NEW)
    assert events == []


@pytest.mark.parametrize(("start", "failed"), [(201, False), (409, True)])
def test_exit_code_and_no_keys_in_the_output(
    rollback, docker, events, monkeypatch, capfd, start, failed
):
    rollback.start = (start, {"id": 7, "slot": "b", "detail": "no"})
    monkeypatch.setattr(sys, "argv", ["deploy.py", NEW])
    message = ""
    if failed:
        with pytest.raises(SystemExit) as stopped:
            deploy.main()
        message = str(stopped.value.code)
        assert message.startswith("Not deployed.")
    else:
        deploy.main()
        assert events[-1] == "image prune --all --force"
    output = "".join(capfd.readouterr()) + message
    assert "secret" not in output
