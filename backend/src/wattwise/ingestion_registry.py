from collections.abc import Callable
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, Request, Response
from sqlalchemy import Connection, insert, select, update
from sqlalchemy.engine import RowMapping

from .accounts import Session, SessionMutation, token_hash
from .api_errors import ApiError
from .db import households
from .household_settings import invalid_field, owned_household
from .ingestion_models import CollectorCreate, DeviceCreate, IngestionModel, RunClock, RunCreate, RunId, encode, timestamp, utc
from .ingestion_tables import collectors, devices, registrations, runs
from .simulation_tables import simulations

router = APIRouter(prefix="/api/v1/households/{household_id}", tags=["collector and device registration"])
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


def metadata(request: Request) -> dict:
    return {"contractVersion": request.state.contract_version, "requestId": request.state.request_id}


def lock_household(conn: Connection, household_id: str, account_id: str):
    # Start with a write so registration is serialized per owner on both SQLite and PostgreSQL.
    owned = conn.scalar(update(households).where(households.c.id == household_id,
                                                households.c.account_id == account_id)
                        .values(revision=households.c.revision).returning(households.c.id))
    if owned is None:
        raise ApiError(404, "not_found", "Household not found.")


def register(request: Request, household_id: str, session: SessionMutation, key: str, resource: str,
             body: IngestionModel, create: Callable[[Connection], dict]) -> dict:
    key_hash = sha256(key.encode()).hexdigest()
    request_hash = sha256(encode(body.model_dump(mode="json")).encode()).hexdigest()
    identity = (registrations.c.household_id == household_id,
                registrations.c.resource == resource, registrations.c.key_hash == key_hash)
    with request.app.state.engine.begin() as conn:
        lock_household(conn, household_id, session.account_id)
        existing = conn.execute(select(registrations).where(*identity)).mappings().one_or_none()
        if existing is not None:
            if existing.request_hash != request_hash:
                raise ApiError(409, "idempotency_conflict", "Use a new idempotency key for a different registration.")
            return existing.response
        response = create(conn)
        saved = response.copy()
        if "token" in saved:
            saved["token"] = None
        conn.execute(insert(registrations).values(household_id=household_id, resource=resource, key_hash=key_hash,
                                                  request_hash=request_hash, response=saved))
        return response


def owned_collector(conn: Connection, household_id: str, collector_id: str) -> RowMapping:
    row = conn.execute(select(collectors).where(collectors.c.household_id == household_id,
                                               collectors.c.id == collector_id)).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "not_found", "Collector not found.")
    return row


def require_unmanaged_collector(conn: Connection, collector_id: str):
    if conn.scalar(select(simulations.c.run_id).where(simulations.c.collector_id == collector_id)) is not None:
        raise ApiError(409, "managed_simulation", "Use the simulation lifecycle endpoints for this collector.")


def collector_view(row: RowMapping) -> dict:
    return {"collectorId": row.id, "name": row.name, "sourceType": row.source,
            "credentialActive": row.token_hash is not None, "lastContactAt": timestamp(row.last_contact_at)}


def device_view(row: RowMapping, source: str) -> dict:
    return {"deviceId": row.id, "name": row.name, "scope": row.scope, "sourceType": source,
            "model": row.model, "collectorId": row.collector_id, "readingRevision": row.reading_revision}


@router.post("/collectors", status_code=201)
def create_collector(request: Request, household_id: str, body: CollectorCreate,
                     session: SessionMutation, key: IdempotencyKey):
    def create(conn: Connection) -> dict:
        token = token_urlsafe(32)
        collector = conn.execute(insert(collectors).values(
            id=str(uuid4()), household_id=household_id, name=body.name, source=body.sourceType, token_hash=token_hash(token),
        ).returning(collectors)).mappings().one()
        return {**collector_view(collector), "token": token}

    return register(request, household_id, session, key, "collectors", body, create)


@router.get("/collectors")
def list_collectors(request: Request, household_id: str, session: Session):
    with request.app.state.engine.connect() as conn:
        owned_household(conn, household_id, session.account_id)
        rows = conn.execute(select(collectors).where(collectors.c.household_id == household_id)
                            .order_by(collectors.c.name, collectors.c.id)).mappings()
        return {"meta": metadata(request), "items": [collector_view(row) for row in rows]}


@router.delete("/collectors/{collector_id}/token", status_code=204)
def revoke_collector_token(request: Request, household_id: str, collector_id: str, session: SessionMutation) -> Response:
    with request.app.state.engine.begin() as conn:
        lock_household(conn, household_id, session.account_id)
        owned_collector(conn, household_id, collector_id)
        require_unmanaged_collector(conn, collector_id)
        revoked = conn.scalar(update(collectors).where(collectors.c.household_id == household_id,
                                                       collectors.c.id == collector_id)
                              .values(token_hash=None).returning(collectors.c.id))
        if revoked is None:
            raise ApiError(404, "not_found", "Collector not found.")
    return Response(status_code=204)


@router.post("/devices", status_code=201)
def create_device(request: Request, household_id: str, body: DeviceCreate,
                  session: SessionMutation, key: IdempotencyKey):
    def create(conn: Connection) -> dict:
        collector = owned_collector(conn, household_id, body.collectorId)
        require_unmanaged_collector(conn, collector.id)
        if collector.source != body.sourceType:
            raise invalid_field("sourceType", "source_mismatch", "Use the same source type as the registered collector.")
        if collector.token_hash is None:
            raise ApiError(409, "collector_revoked", "Register an active collector before assigning a device.")
        device = conn.execute(insert(devices).values(id=str(uuid4()), collector_id=collector.id, name=body.name,
                                                    scope=body.scope, model=body.model).returning(devices)).mappings().one()
        return device_view(device, collector.source)

    return register(request, household_id, session, key, "devices", body, create)


@router.post("/ingestion-runs", status_code=201)
def create_run(request: Request, household_id: str, body: RunCreate,
               session: SessionMutation, key: IdempotencyKey):
    def create(conn: Connection) -> dict:
        collector = owned_collector(conn, household_id, body.collectorId)
        require_unmanaged_collector(conn, collector.id)
        if collector.source != "synthetic" or collector.token_hash is None:
            raise invalid_field("collectorId", "source_mismatch", "Select an active synthetic collector.")
        if conn.scalar(select(runs.c.run_id).where(runs.c.household_id == household_id, runs.c.run_id == body.runId)):
            raise ApiError(409, "run_exists", "Choose a new synthetic run ID for this household.")
        assigned = set(conn.scalars(select(devices.c.id).where(devices.c.collector_id == collector.id)))
        schedule = []
        pairs = set()
        for index, reset in enumerate(body.resetSchedule):
            pair = (reset.deviceId, utc(reset.observedAt))
            if reset.deviceId not in assigned or pair in pairs:
                raise invalid_field(f"resetSchedule.{index}", "invalid_reset_schedule",
                                    "Use an assigned device and a unique reset instant for it.")
            pairs.add(pair)
            schedule.append({"deviceId": reset.deviceId, "observedAt": timestamp(reset.observedAt)})
        conn.execute(insert(runs).values(household_id=household_id, run_id=body.runId, collector_id=collector.id,
                                        clock_at=utc(body.clockAt), reset_schedule=schedule))
        return {"runId": body.runId, "collectorId": collector.id, "clockAt": timestamp(body.clockAt), "resetSchedule": schedule}

    return register(request, household_id, session, key, "runs", body, create)


@router.patch("/ingestion-runs/{run_id}/clock")
def update_clock(request: Request, household_id: str, run_id: RunId, body: RunClock, session: SessionMutation):
    with request.app.state.engine.begin() as conn:
        lock_household(conn, household_id, session.account_id)
        scope = (runs.c.household_id == household_id, runs.c.run_id == run_id)
        row = conn.execute(select(runs).where(*scope)).mappings().one_or_none()
        if row is None:
            raise ApiError(404, "not_found", "Synthetic run not found.")
        require_unmanaged_collector(conn, row.collector_id)
        clock = utc(body.clockAt)
        if clock < utc(row.clock_at):
            raise ApiError(409, "clock_regression", "Use the current clock or advance it for this run.")
        conn.execute(update(runs).where(*scope).values(clock_at=clock))
    return {"runId": run_id, "clockAt": timestamp(clock)}
