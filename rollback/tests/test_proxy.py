import json
from pathlib import Path

import httpx2
import pytest

from rollback import proxy
from rollback.config import Settings, settings


@pytest.fixture
def live_file(monkeypatch, tmp_path):
    file = tmp_path / "slot"
    file.write_text("a")
    monkeypatch.setattr(settings, "live_slot_file", file)
    return file


@pytest.fixture
def shop_replies(monkeypatch):
    """Sets the status both shops answer /health with."""

    def set_status(status):
        transport = httpx2.MockTransport(lambda request: httpx2.Response(status))
        monkeypatch.setattr(proxy, "client", httpx2.Client(transport=transport))

    set_status(200)
    return set_status


def test_proxy_settings_match_the_code():
    config = json.loads((Path(__file__).parents[2] / "proxy" / "caddy.json").read_text())
    file = Settings.model_fields["live_slot_file"].default.as_posix()
    [route] = config["apps"]["http"]["servers"]["visitors"]["routes"]
    assert route["handle"][0]["upstreams"] == [{"dial": f"shop-{{file.{file}}}:8000"}]
    # Changing the proxy's settings while it runs makes it reload, which drops new visitors.
    assert config["admin"] == {"disabled": True}


@pytest.mark.parametrize("slot", ["a", "b"])
def test_switch_writes_only_the_slot(live_file, slot):
    proxy.switch_to(slot)
    assert live_file.read_bytes() == slot.encode()  # a stray space would break the address
    assert proxy.live_slot() == slot


def test_failed_switch_leaves_visitors_where_they_were(live_file, monkeypatch):
    def full_disk(*args):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", full_disk)
    with pytest.raises(OSError):
        proxy.switch_to("b")
    assert proxy.live_slot() == "a"


def test_missing_file_can_be_put_back(live_file):
    live_file.unlink()
    assert proxy.live_slot() is None
    proxy.switch_to("b")
    assert proxy.live_slot() == "b"


def test_command_shows_the_live_slot(live_file, capsys):
    proxy.main([])
    assert capsys.readouterr().out == "a\n"


def test_command_switches_and_shows_the_new_slot(live_file, shop_replies, capsys):
    proxy.main(["b"])
    assert capsys.readouterr().out == "b\n"


def test_command_refuses_an_unknown_slot(live_file):
    with pytest.raises(SystemExit) as error:
        proxy.main(["c"])
    assert error.value.code != 0
    assert proxy.live_slot() == "a"


def test_command_refuses_an_unhealthy_shop(live_file, shop_replies):
    shop_replies(500)
    with pytest.raises(SystemExit, match="shop-b is not healthy"):
        proxy.main(["b"])
    assert proxy.live_slot() == "a"


def test_command_reports_a_failed_switch(live_file, shop_replies, monkeypatch):
    monkeypatch.setattr(settings, "live_slot_file", live_file.parent / "no-folder" / "slot")
    with pytest.raises(SystemExit, match="Visitors were not switched"):
        proxy.main(["b"])


def test_requests_give_up_after_five_seconds():
    assert proxy.client.timeout == httpx2.Timeout(5)


def test_shop_version(monkeypatch):
    replies = [
        httpx2.Response(200, json={"version": "v1"}),
        httpx2.Response(500, json={"version": "v1"}),
        httpx2.Response(200, text="not json"),
    ]
    transport = httpx2.MockTransport(lambda request: replies.pop(0))
    monkeypatch.setattr(proxy, "client", httpx2.Client(transport=transport))
    assert [proxy.shop_version("a") for _ in range(3)] == ["v1", None, None]
