import os
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.logs import logger, setup_logging

VERSION = os.getenv("APP_VERSION", "dev")
setup_logging(VERSION)

app = FastAPI(title="Demo shop", version=VERSION)

PRODUCTS = {
    1: {"id": 1, "name": "Keyboard", "price": 1200},
    2: {"id": 2, "name": "Mouse", "price": 600},
    3: {"id": 3, "name": "Headset", "price": 900},
}

# Serial numbers of the items in stock. Each item sold gets one.
SERIALS = {
    1: [f"KB-{n:03}" for n in range(60)],
    2: [f"MS-{n:03}" for n in range(60)],
    3: [f"HS-{n:03}" for n in range(60)],
}


class OrderRequest(BaseModel):
    product_id: int
    quantity: int = Field(gt=0, le=100)


class Order(BaseModel):
    product: str
    quantity: int
    total: int


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Log every request. A crash becomes a 500 and is logged with its traceback."""
    start = time.perf_counter()
    fields = {"method": request.method, "path": request.url.path}
    try:
        response = await call_next(request)
    except Exception:
        fields |= {"status": 500, "ms": _ms_since(start)}
        logger.exception("request crashed", extra={"fields": fields})
        return JSONResponse({"detail": "Internal server error"}, status_code=500)
    fields |= {"status": response.status_code, "ms": _ms_since(start)}
    logger.info("request", extra={"fields": fields})
    return response


def _ms_since(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": VERSION}


@app.get("/products")
def list_products() -> list[dict]:
    return list(PRODUCTS.values())


@app.post("/orders", status_code=201)
def place_order(order: OrderRequest) -> Order:
    product = PRODUCTS.get(order.product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    serials = [SERIALS[order.product_id].pop() for _ in range(order.quantity)]
    logger.info("items sold", extra={"fields": {"serials": serials}})
    return Order(
        product=product["name"],
        quantity=order.quantity,
        total=product["price"] * order.quantity,
    )
