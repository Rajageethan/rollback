from pathlib import Path

from fastapi.testclient import TestClient

from rollback.config import Settings
from rollback.main import app


def test_health():
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_settings_come_from_environment(monkeypatch):
    monkeypatch.setenv("SHOP_LOG_DIR", "/tmp/other")
    assert Settings().shop_log_dir == Path("/tmp/other")
