from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import simplejson as json
from fastapi import APIRouter, Request
from sqlalchemy import Connection, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import DBAPIError
from starlette.concurrency import run_in_threadpool

from .accounts import OPAQUE_TOKEN, secure_transport, token_hash
from .api_errors import ApiError
from .ingestion_models import (
    EVENT_SOURCE, MEASUREMENTS, ReadingEvent, RejectedReading, encode, event_id_from, parse_event, timestamp, utc,
    valid_measurement,
)
from .ingestion_registry import metadata
from .ingestion_tables import collectors, devices, readings, runs
from .simulation_profile import HISTORY_STEP, LIVE_STEP, reachable, records_stream, sample_id
from .simulation_tables import simulations

router = APIRouter(prefix="/api/v1/collector", tags=["reading ingestion"])
BODY_LIMIT = 1024 * 1024
EVENT_LIMIT = 1000
FUTURE_TOLERANCE = timedelta(seconds=120)
LATE_WINDOW = timedelta(days=30)


def collector_credential(request: Request) -> str:
    secure_transport(request)
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or OPAQUE_TOKEN.fullmatch(token) is None:
        raise ApiError(401, "collector_credential_required", "Use a valid collector bearer credential.")
    return token_hash(token)


def lock_bearer_collector(conn: Connection, credential: str) -> RowMapping:
    # The collector owns its streams. Take its write lock before reading adjacent events or writer state.
    collector = conn.execute(update(collectors).where(collectors.c.token_hash == credential)
                             .values(last_contact_at=collectors.c.last_contact_at).returning(collectors)).mappings().one_or_none()
    if collector is None:
        raise ApiError(401, "collector_credential_required", "Use a valid collector bearer credential.")
    return collector


def parse_integer(value: str) -> int | Decimal:
    return int(value) if len(value) < 312 else Decimal(value)


async def read_envelope(request: Request) -> list:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > BODY_LIMIT:
            raise ApiError(413, "batch_too_large", "Send an ingestion batch of at most 1 MiB.")
        data.extend(chunk)
    try:
        body = json.loads(data.decode("utf-8"), use_decimal=True, parse_int=parse_integer)
    except (ValueError, RecursionError, ArithmeticError) as exc:
        raise ApiError(400, "invalid_json", "Send a valid UTF-8 JSON batch.") from exc
    if (not isinstance(body, dict) or body.keys() != {"schema_version", "events"}
            or type(body["schema_version"]) is not int or body["schema_version"] != 1
            or not isinstance(body["events"], list) or not 1 <= len(body["events"]) <= EVENT_LIMIT):
        raise ApiError(422, "invalid_batch", "Send a version 1 batch containing 1–1,000 events.")
    return body["events"]


def same_event(old: str, raw: dict) -> bool:
    stored = json.loads(old, use_decimal=True)
    return (stored == raw and type(raw.get("counter_epoch")) is int
            and all(raw[name] is None or valid_measurement(raw[name]) for name in MEASUREMENTS))


def latest_matching(conn: Connection, query) -> RowMapping | None:
    return conn.execute(query.order_by(readings.c.observed_at.desc()).limit(1)).mappings().one_or_none()


def require_counter_evidence(conn: Connection, stream, event: ReadingEvent, run: RowMapping | None):
    at = event.observed_at
    previous_query = stream.where(readings.c.observed_at < at)
    next_query = stream.where(readings.c.observed_at > at)
    previous = latest_matching(conn, previous_query)
    previous_epoch = previous.epoch if previous is not None else 0
    energy = event.energy_import_total_kwh
    evidence = event.reset_evidence

    if evidence is not None:
        prior_counter = latest_matching(conn, previous_query.where(readings.c.energy_kwh.is_not(None)))
        scheduled = (run is not None and evidence.kind == "simulated_reset" and
                     {"deviceId": event.device_id, "observedAt": timestamp(at)} in run.reset_schedule)
        if (not scheduled or energy is None or prior_counter is None or event.counter_epoch != previous_epoch + 1
                or prior_counter.epoch != previous_epoch or prior_counter.event_id != str(evidence.previous_event_id)
                or energy >= Decimal(prior_counter.energy_kwh) or conn.execute(next_query.limit(1)).first() is not None):
            raise RejectedReading("reset_evidence_required", "A reset needs a scheduled lower counter and its preceding accepted counter.")
        return

    if event.counter_epoch != previous_epoch:
        raise RejectedReading("reset_evidence_required", "Open each new counter epoch with a verified reset.")
    if energy is None:
        return
    prior_counter = latest_matching(conn, previous_query.where(readings.c.energy_kwh.is_not(None)))
    following_counter = conn.execute(next_query.where(readings.c.energy_kwh.is_not(None))
                                     .order_by(readings.c.observed_at).limit(1)).mappings().one_or_none()
    if (prior_counter is not None and (prior_counter.epoch != event.counter_epoch or energy < Decimal(prior_counter.energy_kwh))
            or following_counter is not None and (following_counter.epoch != event.counter_epoch
                                                  or energy > Decimal(following_counter.energy_kwh))):
        raise RejectedReading("reset_evidence_required", "The counter must fit its neighbours and preserve verified reset evidence.")


def store_event(conn: Connection, raw, event_id: str | None, collector: RowMapping, assigned: dict,
                run_cache: dict, received_at: datetime, changed: set[str], simulation: RowMapping | None) -> tuple[str, datetime, datetime]:
    if event_id is None:
        raise RejectedReading("invalid_event", "Supply a valid UUID for event_id.")
    device_id = raw.get("device_id")
    if raw.get("collector_id") != collector.id or not isinstance(device_id, str) or device_id not in assigned:
        raise RejectedReading("device_unavailable", "Use a device assigned to this collector.")
    existing = conn.execute(select(readings.c.payload, readings.c.received_at, readings.c.observed_at)
                            .where(readings.c.collector_id == collector.id, readings.c.event_id == event_id)).one_or_none()
    if existing is not None:
        if not same_event(existing.payload, raw):
            raise RejectedReading("event_conflict", "This collector already used the event ID with different data.")
        return "already_stored", existing.received_at, utc(existing.observed_at)

    event = parse_event(raw)
    device = assigned[device_id]
    if event.measurement_scope != device.scope or event.source_kind != EVENT_SOURCE[collector.source]:
        raise RejectedReading("device_unavailable", "Match scope and source to the registered device.")
    clock = received_at
    run = None
    if collector.source == "synthetic":
        run_id = event.sample_run_id
        if run_id not in run_cache:
            run_cache[run_id] = conn.execute(select(runs).where(runs.c.household_id == collector.household_id,
                                                               runs.c.run_id == run_id,
                                                               runs.c.collector_id == collector.id)).mappings().one_or_none()
        run = run_cache[run_id]
        if run is None:
            raise RejectedReading("device_unavailable", "Use a synthetic run registered to this collector.")
        clock = utc(run.clock_at)
    elif event.sample_run_id is not None:
        raise RejectedReading("invalid_event", "Use a null run ID for physical readings.")

    at = event.observed_at
    if simulation is not None:
        history_end = utc(simulation.history_end)
        offset = (at - history_end).total_seconds()
        allowed = (
            simulation.state == "importing" and utc(simulation.history_start) <= at <= history_end and offset % HISTORY_STEP == 0
            or simulation.state == "running" and history_end < at <= clock and offset % LIVE_STEP == 0
            and reachable(simulation.scenario, int((clock - history_end).total_seconds()))
            and records_stream(simulation.scenario, device.model, offset)
        )
        if not allowed or event.sample_run_id != simulation.run_id:
            raise RejectedReading("invalid_observation_time", "Use the active simulator phase and its authorized clock.")
        if event_id != sample_id(collector.id, simulation.run_id, device.model, timestamp(at)):
            raise RejectedReading("invalid_event", "Use the deterministic event ID for this run, device and step.")
    if at - clock > FUTURE_TOLERANCE or utc(event.collected_at) - clock > FUTURE_TOLERANCE:
        raise RejectedReading("invalid_observation_time", "The timestamp is more than 120 seconds ahead of the authorized clock.")
    run_key = event.sample_run_id or ""
    stream = select(readings).where(readings.c.device_id == device_id, readings.c.run_key == run_key)
    if conn.execute(stream.where(readings.c.observed_at == at)).first() is not None:
        raise RejectedReading("observation_conflict", "Another event occupies this device and run observation time.")
    latest = latest_matching(conn, stream)
    if latest is not None and utc(latest.observed_at) - at > LATE_WINDOW:
        raise RejectedReading("outside_late_window", "The observation is over 30 days behind the newest stored reading.")
    require_counter_evidence(conn, stream, event, run)
    conn.execute(insert(readings).values(
        id=str(uuid4()), collector_id=collector.id, device_id=device_id, run_key=run_key, event_id=event_id,
        observed_at=at, received_at=received_at, energy_kwh=None if event.energy_import_total_kwh is None else str(event.energy_import_total_kwh),
        epoch=event.counter_epoch, payload=encode(raw),
    ))
    changed.add(device_id)
    return "accepted", received_at, at


def commit_batch(request: Request, credential: str, events: list) -> dict:
    outcomes = []
    try:
        with request.app.state.engine.begin() as conn:
            collector = lock_bearer_collector(conn, credential)
            received_at = datetime.now(UTC)
            simulation = conn.execute(select(simulations).where(simulations.c.collector_id == collector.id)).mappings().one_or_none()
            assigned = {row.id: row for row in conn.execute(select(devices.c.id, devices.c.scope, devices.c.model)
                                                           .where(devices.c.collector_id == collector.id))}
            changed = set()
            run_cache = {}
            live_contact = False
            for index, raw in enumerate(events):
                event_id = event_id_from(raw.get("event_id")) if isinstance(raw, dict) else None
                try:
                    status, receipt, observed = store_event(conn, raw, event_id, collector, assigned, run_cache, received_at, changed, simulation)
                    code = message = None
                    live_contact |= (simulation is not None and simulation.state == "running"
                                     and observed > utc(simulation.history_end))
                except RejectedReading as exc:
                    status, receipt, code, message = "rejected", None, exc.code, exc.message
                outcomes.append({"eventIndex": index, "eventId": event_id, "status": status, "receivedAt": timestamp(receipt),
                                 "code": code, "message": message})
            conn.execute(update(collectors).where(collectors.c.id == collector.id).values(last_contact_at=received_at))
            if live_contact:
                clock = conn.scalar(select(runs.c.clock_at).where(runs.c.household_id == simulation.household_id,
                                                                  runs.c.run_id == simulation.run_id))
                if reachable(simulation.scenario, int((utc(clock) - utc(simulation.history_end)).total_seconds())):
                    conn.execute(update(simulations).where(simulations.c.collector_id == collector.id).values(last_contact_at=clock))
            if changed:
                conn.execute(update(devices).where(devices.c.id.in_(changed)).values(reading_revision=devices.c.reading_revision + 1))
    except DBAPIError as exc:
        raise ApiError(503, "ingestion_unavailable", "Storage could not confirm the batch. Retry the original event IDs.") from exc
    return {"meta": metadata(request), "results": outcomes}


@router.post("/readings/batch", openapi_extra={"requestBody": {"required": True, "content": {
    "application/json": {"schema": {"type": "object", "required": ["schema_version", "events"], "properties": {
        "schema_version": {"const": 1}, "events": {"type": "array", "minItems": 1, "maxItems": EVENT_LIMIT, "items": {}},
    }}},
}}})
async def ingest(request: Request):
    credential = collector_credential(request)
    events = await read_envelope(request)
    return await run_in_threadpool(commit_batch, request, credential, events)
