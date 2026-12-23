from datetime import UTC, datetime

import httpx2
import pytest
from fastapi.testclient import TestClient

from rollback import db, proxy
from rollback.config import settings
from rollback.main import app
from rollback.watcher import Watcher

DEPLOY = {"Authorization": "Bearer deploy-test"}
OWNER = {"Authorization": "Bearer owner-test"}


@pytest.fixture
def client(shops, monkeypatch):
    monkeypatch.setattr(settings, "deploy_key", "deploy-test")
    monkeypatch.setattr(settings, "owner_key", "owner-test")
    return TestClient(app)


def start(client, version):
    return client.post("/deployments", json={"version": version}, headers=DEPLOY)


def ready(client, deployment_id):
    return client.post(f"/deployments/{deployment_id}/ready", headers=DEPLOY)


@pytest.fixture
def v1_good(client):
    ready(client, start(client, "v1").json()["id"])
    db.mark_good(1)


def open_incident():
    now = datetime.now(UTC)
    db.open_incident(db.live_deployment(), "test", "error", now, now)


def test_first_deployment_uses_slot_a(client, shops):
    reply = start(client, "v1")
    assert reply.status_code == 201
    assert reply.json() == {"id": 1, "slot": "a"}
    assert ready(client, 1).status_code == 200
    assert db.live_deployment()["status"] == "watching"


def test_second_deployment_uses_the_idle_slot(client, shops, v1_good):
    assert start(client, "v2").json() == {"id": 2, "slot": "b"}
    assert shops.live == "a"
    assert ready(client, 2).status_code == 200
    assert shops.live == "b"
    assert db.last_good()["version"] == "v1"


def test_deploy_is_refused_during_the_watch_period(client):
    ready(client, start(client, "v1").json()["id"])
    reply = start(client, "v2")
    assert reply.status_code == 409
    assert "still being watched" in reply.json()["detail"]


def test_live_version_is_not_deployed_over_the_last_good_one(client, shops, v1_good):
    ready(client, start(client, "v2").json()["id"])
    db.mark_good(2)
    reply = start(client, "v2")
    assert reply.status_code == 409
    assert "already live" in reply.json()["detail"]
    assert db.last_good()["version"] == "v1"


def test_both_deploy_calls_are_refused_during_an_incident(client, shops, v1_good):
    start(client, "v2")
    open_incident()
    assert start(client, "v3").status_code == 409
    assert ready(client, 2).status_code == 409
    assert shops.live == "a"
    assert client.post("/incidents/1/close", headers=OWNER).status_code == 200
    assert ready(client, 2).status_code == 200


def test_abandoned_deployment_is_replaced(client, shops, v1_good):
    start(client, "v2")
    assert start(client, "v3").json() == {"id": 3, "slot": "b"}
    assert ready(client, 2).status_code == 409
    assert db.live_deployment()["version"] == "v1"


def test_overwritten_version_is_no_longer_last_good(client, shops, v1_good):
    ready(client, start(client, "v2").json()["id"])
    db.mark_good(2)
    assert db.last_good()["version"] == "v1"
    start(client, "v3")
    assert db.last_good() is None


@pytest.mark.parametrize("running", [None, "v9"])
def test_stopped_or_wrong_shop_does_not_go_live(client, shops, v1_good, running):
    start(client, "v2")
    shops.versions["b"] = running
    assert ready(client, 2).status_code == 502
    assert shops.live == "a"


def test_silent_proxy_during_a_deploy_saves_nothing(client, shops, v1_good):
    start(client, "v2")
    shops.proxy_down = True
    assert ready(client, 2).status_code == 502
    assert db.live_deployment()["version"] == "v1"
    shops.proxy_down = False
    assert ready(client, 2).status_code == 200


def test_crash_after_the_switch_ends_on_the_old_version(client, shops, v1_good, monkeypatch):
    start(client, "v2")
    with monkeypatch.context() as patch:
        patch.setattr(db, "go_live", lambda *args: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            ready(client, 2)
    assert shops.live == "b"
    Watcher().check()
    assert shops.live == "a"


def test_late_switch_after_a_timeout_is_undone(client, shops, v1_good, monkeypatch):
    def slow_switch(slot):
        shops.live = slot
        raise httpx2.ReadTimeout("too slow")

    start(client, "v2")
    with monkeypatch.context() as patch:
        patch.setattr(proxy, "switch_to", slow_switch)
        assert ready(client, 2).status_code == 502
    Watcher().check()
    assert shops.live == "a"


def test_incidents_can_be_read_and_closed_once(client, v1_good):
    open_incident()
    assert [i["id"] for i in client.get("/incidents", headers=OWNER).json()] == [1]
    assert client.get("/incidents/1", headers=OWNER).json()["version"] == "v1"
    assert client.post("/incidents/1/close", headers=OWNER).json()["status"] == "closed"
    assert client.post("/incidents/1/close", headers=OWNER).status_code == 409


def test_unknown_ids(client):
    assert ready(client, 99).status_code == 404
    assert client.get("/incidents/99", headers=OWNER).status_code == 404
    assert client.post("/incidents/99/close", headers=OWNER).status_code == 404


@pytest.mark.parametrize("version", ["", "a b", "../x", "-v1", "x" * 200])
def test_version_must_be_a_valid_image_tag(client, version):
    assert start(client, version).status_code == 422


ENDPOINTS = [
    ("POST", "/deployments", DEPLOY),
    ("POST", "/deployments/1/ready", DEPLOY),
    ("GET", "/incidents", OWNER),
    ("GET", "/incidents/1", OWNER),
    ("POST", "/incidents/1/close", OWNER),
]


@pytest.mark.parametrize(("method", "path", "right_key"), ENDPOINTS)
def test_every_endpoint_needs_its_own_key(client, monkeypatch, method, path, right_key):
    wrong_key = OWNER if right_key is DEPLOY else DEPLOY
    for headers in ({}, {"Authorization": "Bearer "}, {"Authorization": "Bearer é"}, wrong_key):
        encoded = {name: value.encode() for name, value in headers.items()}
        assert client.request(method, path, headers=encoded).status_code == 401
    assert client.request(method, path, headers=right_key).status_code != 401

    monkeypatch.setattr(settings, "deploy_key", "")
    monkeypatch.setattr(settings, "owner_key", "")
    for headers in ({}, {"Authorization": "Bearer "}, right_key):
        assert client.request(method, path, headers=headers).status_code == 401
