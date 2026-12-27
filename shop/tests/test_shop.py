import json

import pytest
from fastapi.testclient import TestClient

from app import main
from app.logs import setup_logging

client = TestClient(main.app)


def test_health_reports_version():
    assert client.get("/health").json() == {"status": "ok", "version": main.VERSION}


def test_lists_products():
    assert [p["name"] for p in client.get("/products").json()] == [
        "Keyboard",
        "Mouse",
        "Headset",
    ]


def test_order_total():
    response = client.post("/orders", json={"product_id": 1, "quantity": 2})
    assert response.status_code == 201
    assert response.json() == {"product": "Keyboard", "quantity": 2, "total": 2400}


def test_each_item_sold_uses_a_serial_number():
    before = len(main.SERIALS[2])
    client.post("/orders", json={"product_id": 2, "quantity": 3})
    assert len(main.SERIALS[2]) == before - 3


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"product_id": 99, "quantity": 1}, 404),
        ({"product_id": 1, "quantity": 0}, 422),
    ],
)
def test_bad_orders_are_rejected(body, status):
    assert client.post("/orders", json=body).status_code == status


def test_crash_is_logged_with_version_and_traceback(tmp_path, monkeypatch):
    log_file = tmp_path / "shop.log"
    monkeypatch.setenv("LOG_FILE", str(log_file))
    setup_logging("v-test")
    monkeypatch.setattr(main, "PRODUCTS", None)

    response = client.post("/orders", json={"product_id": 1, "quantity": 1})

    monkeypatch.delenv("LOG_FILE")
    setup_logging(main.VERSION)
    assert response.status_code == 500
    entry = json.loads(log_file.read_text(encoding="utf-8").splitlines()[-1])
    assert entry["level"] == "ERROR"
    assert entry["version"] == "v-test"
    assert entry["path"] == "/orders"
    assert "AttributeError" in entry["error"]
