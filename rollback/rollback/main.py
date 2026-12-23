import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from rollback import api, db
from rollback.watcher import Watcher


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    db.create_tables()
    watcher = Watcher()
    threading.Thread(target=watcher.run, name="watcher", daemon=True).start()
    yield
    watcher.stop.set()


app = FastAPI(title="Rollback", version="0.1.0", lifespan=lifespan)
app.include_router(api.deploys)
app.include_router(api.incidents)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
