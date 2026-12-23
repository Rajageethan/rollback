import json

import httpx2
import pytest

from rollback import proxy


class FakeNetwork:
    """Stands in for the proxy's admin port and both shops."""

    def __init__(self):
        self.live = "shop-a:8000"
        self.shop_status = 200
        self.proxy_error = None
        self.switch_requests = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/health":
            return httpx2.Response(self.shop_status)
        assert str(request.url) == "http://proxy:2019/id/shop/upstreams"
        if self.proxy_error:
            raise self.proxy_error
        if request.method == "PATCH":
            self.switch_requests.append(json.loads(request.content))
            self.live = self.switch_requests[-1][0]["dial"]
            return httpx2.Response(200)
        return httpx2.Response(200, json=[{"dial": self.live}])


@pytest.fixture
def network(monkeypatch):
    fake = FakeNetwork()
    monkeypatch.setattr(proxy, "client", httpx2.Client(transport=httpx2.MockTransport(fake)))
    return fake


@pytest.mark.parametrize("slot", ["a", "b"])
def test_live_slot(network, slot):
    network.live = f"shop-{slot}:8000"
    assert proxy.live_slot() == slot


@pytest.mark.parametrize("slot", ["a", "b"])
def test_switch_sends_the_new_address(network, slot):
    proxy.switch_to(slot)
    assert network.switch_requests == [[{"dial": f"shop-{slot}:8000"}]]


def test_command_shows_the_live_slot(network, capsys):
    proxy.main([])
    assert capsys.readouterr().out == "a\n"
    assert network.switch_requests == []


def test_command_switches_and_shows_the_new_slot(network, capsys):
    proxy.main(["b"])
    assert capsys.readouterr().out == "b\n"


def test_command_refuses_an_unknown_slot(network):
    with pytest.raises(SystemExit) as error:
        proxy.main(["c"])
    assert error.value.code != 0
    assert network.switch_requests == []


def test_command_refuses_an_unhealthy_shop(network):
    network.shop_status = 500
    with pytest.raises(SystemExit, match="shop-b is not healthy"):
        proxy.main(["b"])
    assert network.switch_requests == []


def test_command_reports_a_silent_proxy(network):
    network.proxy_error = httpx2.ConnectTimeout("no answer")
    with pytest.raises(SystemExit, match="see which shop is live"):
        proxy.main(["b"])
    assert network.switch_requests == []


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
