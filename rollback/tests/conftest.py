import httpx2
import pytest

from rollback import db, proxy
from rollback.config import settings


class FakeShops:
    """Stands in for the proxy and both shops."""

    def __init__(self):
        self.live = "a"
        self.proxy_down = False
        self.versions = {"a": "v1", "b": "v2"}  # None means the shop has stopped

    def live_slot(self):
        if self.proxy_down:
            raise httpx2.ConnectError("proxy is down")
        return self.live

    def switch_to(self, slot):
        self.live_slot()
        self.live = slot

    def shop_version(self, slot):
        return self.versions[slot]

    def shop_is_healthy(self, slot):
        return self.versions[slot] is not None


@pytest.fixture
def shops(monkeypatch, tmp_path):
    """A fake proxy and shops, with an empty database and log folder."""
    fake = FakeShops()
    for name in ("live_slot", "switch_to", "shop_version", "shop_is_healthy"):
        monkeypatch.setattr(proxy, name, getattr(fake, name))
    monkeypatch.setattr(settings, "db_file", tmp_path / "test.db")
    monkeypatch.setattr(settings, "shop_log_dir", tmp_path)
    db.create_tables()
    return fake
