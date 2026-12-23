"""The REST API: deploys for GitHub Actions, incidents for the owner."""

import secrets
from datetime import UTC, datetime
from typing import Annotated

import httpx2
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from rollback import db, proxy
from rollback.config import settings

Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]


def _check_key(credentials: HTTPAuthorizationCredentials | None, key: str) -> None:
    # An unset key refuses everyone. compare_digest does not leak the key through timing.
    given = credentials.credentials if credentials else ""
    if not key or not secrets.compare_digest(given.encode(), key.encode()):
        raise HTTPException(401, "Missing or wrong key")


def needs_deploy_key(credentials: Credentials) -> None:
    _check_key(credentials, settings.deploy_key)


def needs_owner_key(credentials: Credentials) -> None:
    _check_key(credentials, settings.owner_key)


deploys = APIRouter(prefix="/deployments", dependencies=[Depends(needs_deploy_key)])
incidents = APIRouter(prefix="/incidents", dependencies=[Depends(needs_owner_key)])


class NewDeployment(BaseModel):
    # The version is used as a Docker image tag, so it follows Docker's rules.
    version: str = Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")


def _refuse_if_not_allowed_now() -> None:
    if db.get_open_incident():
        raise HTTPException(409, "An incident is open. Close it before deploying")
    live = db.live_deployment()
    if live and live["status"] == "watching":
        raise HTTPException(
            409,
            f"{live['version']} is still being watched. That ends {settings.watch_seconds} seconds "
            f"after {settings.min_visits} visits have worked",
        )


@deploys.post("", status_code=201)
def start_deployment(new: NewDeployment) -> dict:
    with proxy.switch_lock:
        _refuse_if_not_allowed_now()
        live = db.live_deployment()
        if live and live["version"] == new.version:
            # A second copy would overwrite the version we can go back to.
            raise HTTPException(409, f"{new.version} is already live")
        deployment = db.start_deployment(new.version)
    return {"id": deployment["id"], "slot": deployment["slot"]}


@deploys.post("/{deployment_id}/ready")
def make_live(deployment_id: int) -> dict:
    with proxy.switch_lock:
        deployment = db.get_deployment(deployment_id)
        if deployment is None:
            raise HTTPException(404, "No such deployment")
        if deployment["status"] != "starting":
            raise HTTPException(409, f"This deployment is already {deployment['status']}")
        _refuse_if_not_allowed_now()

        slot, version = deployment["slot"], deployment["version"]
        running = proxy.shop_version(slot)
        if running != version:
            found = f"is running {running}" if running else "is not healthy"
            raise HTTPException(502, f"shop-{slot} {found}, expected {version}")

        # Switch first, then save. If we stop in between, the watcher switches back.
        now = datetime.now(UTC)
        try:
            proxy.switch_to(slot)
        except httpx2.HTTPError as error:
            raise HTTPException(502, "The proxy did not confirm the switch") from error
        db.go_live(deployment_id, now)
    return db.get_deployment(deployment_id)


@incidents.get("")
def list_incidents() -> list[dict]:
    return db.list_incidents()


@incidents.get("/{incident_id}")
def get_incident(incident_id: int) -> dict:
    incident = db.get_incident(incident_id)
    if incident is None:
        raise HTTPException(404, "No such incident")
    return incident | {"steps": db.list_steps(incident_id)}


@incidents.post("/{incident_id}/close")
def close_incident(incident_id: int) -> dict:
    if get_incident(incident_id)["status"] == "closed":
        raise HTTPException(409, "This incident is already closed")
    db.close_incident(incident_id, datetime.now(UTC))
    return get_incident(incident_id)
