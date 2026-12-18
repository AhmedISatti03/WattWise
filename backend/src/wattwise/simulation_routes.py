from contextlib import contextmanager
from datetime import datetime, timedelta
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import Connection, delete, func, insert, select, update
from sqlalchemy.engine import RowMapping

from .accounts import Session, SessionMutation, token_hash
from .api_errors import ApiError
from .household_settings import invalid_field, owned_household
from .ingestion import collector_credential, lock_bearer_collector
from .ingestion_models import IngestionModel, RunId, ScenarioInstant, timestamp, utc
from .ingestion_registry import lock_household
from .ingestion_tables import collectors, devices, readings, runs
from .reading_queries import reading_snapshot
from .simulation_profile import (
    COLLECTOR_UNREACHABLE, DEVICE_NAMES, DEVICE_STALE, HEARTBEAT_STEP, HISTORY_STEP, LIVE_STEP,
    STREAMS, VERSION, Profile, Scenario, reachable, valid_range,
)
from .simulation_tables import simulations

owner_router = APIRouter(prefix="/api/v1/households/{household_id}/simulations", tags=["synthetic simulation"])
writer_router = APIRouter(prefix="/api/v1/simulator", tags=["simulation writer"])


class SimulationCreate(IngestionModel):
    runId: RunId
    seed: Annotated[int, Field(strict=True, ge=0, le=2**53 - 1)]
    scenario: Scenario
    historyStart: ScenarioInstant
    historyEnd: ScenarioInstant
    cutoffAt: ScenarioInstant


class SimulationStart(IngestionModel):
    phase: Literal["history", "live"]


class SimulationPosition(IngestionModel):
    at: ScenarioInstant


class ResetConfirmation(IngestionModel):
    confirmRunId: RunId


def profile_for(row: RowMapping) -> Profile:
    return Profile(row.seed, row.scenario, row.timezone, utc(row.history_start), utc(row.history_end), utc(row.cutoff_at))


def require_simulation(conn: Connection, household_id: str, run_id: str) -> RowMapping:
    row = conn.execute(select(simulations).where(simulations.c.household_id == household_id, simulations.c.run_id == run_id,
                                                 simulations.c.state != "reset")).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "not_found", "Simulation run not found.")
    return row


def stored_count(conn: Connection, simulation: RowMapping) -> int:
    return conn.scalar(select(func.count()).select_from(readings).where(readings.c.collector_id == simulation.collector_id,
                                                                         readings.c.run_key == simulation.run_id))


def clock_for(conn: Connection, simulation: RowMapping) -> datetime:
    return utc(conn.scalar(select(runs.c.clock_at).where(runs.c.household_id == simulation.household_id,
                                                       runs.c.run_id == simulation.run_id)))


def simulation_status(conn: Connection, simulation: RowMapping) -> dict:
    profile = profile_for(simulation)
    clock = clock_for(conn, simulation)
    contact = simulation.last_contact_at
    elapsed = (clock - utc(contact)).total_seconds() if contact is not None else None
    collector_state = "waiting" if elapsed is None else "unreachable" if elapsed >= COLLECTOR_UNREACHABLE else "reachable"
    registered = conn.execute(select(devices).where(devices.c.collector_id == simulation.collector_id)).mappings().all()
    statuses = {}
    for device in registered:
        latest = conn.execute(select(readings.c.observed_at, readings.c.received_at)
                              .where(readings.c.device_id == device.id, readings.c.run_key == simulation.run_id,
                                     readings.c.observed_at <= clock).order_by(readings.c.observed_at.desc()).limit(1)).one_or_none()
        observed = latest.observed_at if latest is not None else None
        if observed is None:
            state = "unavailable"
        elif contact is None:
            state = "recorded"
        else:
            state = "stale" if clock - utc(observed) >= timedelta(seconds=DEVICE_STALE) else "reporting"
        statuses[device.model] = {"deviceId": device.id, "name": device.name, "scope": device.scope, "status": state,
                                 "lastReadingAt": timestamp(observed), "lastReceivedAt": timestamp(latest.received_at if latest else None)}
    return {"runId": simulation.run_id, "sourceType": "synthetic", "scenario": profile.scenario, "seed": profile.seed,
            "scenarioVersion": simulation.version, "timezone": profile.timezone, "state": simulation.state,
            "collectorId": simulation.collector_id, "historyImported": simulation.imported,
            "historyStart": timestamp(profile.history_start), "historyEnd": timestamp(profile.history_end),
            "cutoffAt": timestamp(profile.cutoff), "clockAt": timestamp(clock), "progressAt": timestamp(simulation.progress_at),
            "storedCount": stored_count(conn, simulation), "expectedHistoryCount": profile.expected_count(live=False),
            "expectedFinalCount": profile.expected_count(live=True), "devices": statuses,
            "collector": {"status": collector_state, "lastContactAt": timestamp(contact),
                          "lastHeartbeatAt": timestamp(simulation.last_heartbeat_at)}}


@owner_router.post("", status_code=201)
def create_simulation(request: Request, household_id: str, body: SimulationCreate, session: SessionMutation):
    with request.app.state.engine.begin() as conn:
        lock_household(conn, household_id, session.account_id)
        home = owned_household(conn, household_id, session.account_id)
        profile = Profile(body.seed, body.scenario, home.timezone, body.historyStart, body.historyEnd, body.cutoffAt)
        if not valid_range(profile):
            raise invalid_field("cutoffAt", "invalid_simulation_range", "Use a whole-minute history and a 10-second live cadence long enough for the chosen scenario.")
        existing = conn.execute(select(simulations).where(simulations.c.household_id == household_id,
                                                           simulations.c.run_id == body.runId)).mappings().one_or_none()
        if existing is not None and existing.state != "reset" and profile_for(existing) == profile:
            return simulation_status(conn, existing)
        if conn.scalar(select(runs.c.run_id).where(runs.c.household_id == household_id, runs.c.run_id == body.runId)):
            raise ApiError(409, "run_exists", "Use a fresh run ID for a different or reset simulation.")
        collector_id = str(uuid4())
        conn.execute(insert(collectors).values(id=collector_id, household_id=household_id, source="synthetic",
                                             name=f"Simulation {body.runId}"))
        conn.execute(insert(devices), [
            {"id": str(uuid4()), "collector_id": collector_id, "name": name,
             "scope": "household" if stream == "household" else "appliance", "model": stream}
            for stream, name in zip(STREAMS, DEVICE_NAMES, strict=True)
        ])
        conn.execute(insert(runs).values(household_id=household_id, run_id=body.runId, collector_id=collector_id,
                                        clock_at=profile.history_end, reset_schedule=[]))
        conn.execute(insert(simulations).values(household_id=household_id, run_id=body.runId, collector_id=collector_id,
                                               version=VERSION, seed=profile.seed, scenario=profile.scenario, timezone=profile.timezone,
                                               history_start=profile.history_start, history_end=profile.history_end,
                                               cutoff_at=profile.cutoff, state="ready", imported=False))
        return simulation_status(conn, require_simulation(conn, household_id, body.runId))


@owner_router.get("/{run_id}")
def get_simulation(request: Request, household_id: str, run_id: RunId, session: Session):
    with reading_snapshot(request) as conn:
        owned_household(conn, household_id, session.account_id)
        return simulation_status(conn, require_simulation(conn, household_id, run_id))


def lock_owner_simulation(conn: Connection, household_id: str, run_id: str, account_id: str) -> RowMapping:
    lock_household(conn, household_id, account_id)
    simulation = require_simulation(conn, household_id, run_id)
    conn.execute(update(collectors).where(collectors.c.id == simulation.collector_id)
                 .values(last_contact_at=collectors.c.last_contact_at))
    return require_simulation(conn, household_id, run_id)


@owner_router.post("/{run_id}/start")
def start_simulation(request: Request, household_id: str, run_id: RunId, body: SimulationStart, session: SessionMutation):
    with request.app.state.engine.begin() as conn:
        simulation = lock_owner_simulation(conn, household_id, run_id, session.account_id)
        if simulation.state in ("running", "importing"):
            raise ApiError(409, "writer_active", "Stop the active writer before starting another.")
        if simulation.state == "completed" or (body.phase == "live") != simulation.imported:
            raise ApiError(409, "simulation_phase", "Import history once before running the live phase. Use a new run ID for a fresh replay.")
        token = token_urlsafe(32)
        state = "running" if body.phase == "live" else "importing"
        conn.execute(update(collectors).where(collectors.c.id == simulation.collector_id).values(token_hash=token_hash(token)))
        conn.execute(update(simulations).where(simulations.c.collector_id == simulation.collector_id).values(state=state))
        return {**simulation_status(conn, require_simulation(conn, household_id, run_id)), "token": token}


def set_state(conn: Connection, simulation: RowMapping, state: str, **values):
    conn.execute(update(collectors).where(collectors.c.id == simulation.collector_id).values(token_hash=None))
    conn.execute(update(simulations).where(simulations.c.collector_id == simulation.collector_id).values(state=state, **values))


@owner_router.post("/{run_id}/stop")
def stop_simulation(request: Request, household_id: str, run_id: RunId, session: SessionMutation):
    with request.app.state.engine.begin() as conn:
        simulation = lock_owner_simulation(conn, household_id, run_id, session.account_id)
        if simulation.state in ("running", "importing"):
            set_state(conn, simulation, "paused")
        return simulation_status(conn, require_simulation(conn, household_id, run_id))


@owner_router.post("/{run_id}/reset")
def reset_simulation(request: Request, household_id: str, run_id: RunId, body: ResetConfirmation, session: SessionMutation):
    if body.confirmRunId != run_id:
        raise invalid_field("confirmRunId", "confirmation_required", "Confirm the exact synthetic run ID to reset it.")
    with request.app.state.engine.begin() as conn:
        simulation = lock_owner_simulation(conn, household_id, run_id, session.account_id)
        set_state(conn, simulation, "reset", progress_at=None, last_contact_at=None, last_heartbeat_at=None)
        deleted = conn.execute(delete(readings).where(readings.c.collector_id == simulation.collector_id,
                                                      readings.c.run_key == run_id)).rowcount
        conn.execute(update(devices).where(devices.c.collector_id == simulation.collector_id)
                     .values(reading_revision=devices.c.reading_revision + 1))
    return {"runId": run_id, "state": "reset", "deletedReadings": deleted}


@contextmanager
def writer_simulation(request: Request):
    credential = collector_credential(request)
    with request.app.state.engine.begin() as conn:
        collector = lock_bearer_collector(conn, credential)
        simulation = conn.execute(select(simulations).where(simulations.c.collector_id == collector.id,
                                                             simulations.c.state.in_(("running", "importing")))).mappings().one_or_none()
        if simulation is None:
            raise ApiError(403, "simulation_writer_required", "Use the active writer credential for a synthetic run.")
        yield conn, simulation


@writer_router.put("/clock")
def advance_clock(request: Request, body: SimulationPosition):
    with writer_simulation(request) as (conn, simulation):
        if simulation.state != "running":
            raise ApiError(409, "invalid_clock_step", "History imports use the fixed history cutoff clock.")
        current = clock_for(conn, simulation)
        progress = utc(simulation.progress_at)
        if (body.at < current or body.at > utc(simulation.cutoff_at)
                or body.at not in (current, progress + timedelta(seconds=LIVE_STEP))):
            raise ApiError(409, "invalid_clock_step", "Advance from the committed progress by one live interval.")
        conn.execute(update(runs).where(runs.c.household_id == simulation.household_id, runs.c.run_id == simulation.run_id)
                     .values(clock_at=body.at))
    return {"clockAt": timestamp(body.at)}


@writer_router.put("/progress")
def checkpoint(request: Request, body: SimulationPosition):
    with writer_simulation(request) as (conn, simulation):
        profile = profile_for(simulation)
        progress = utc(simulation.progress_at) if simulation.progress_at else None
        if simulation.state == "importing":
            valid = (profile.history_start <= body.at <= profile.history_end
                     and (body.at - profile.history_start).total_seconds() % HISTORY_STEP == 0
                     and (progress is None or progress <= body.at))
        else:
            valid = body.at in (progress, progress + timedelta(seconds=LIVE_STEP)) and body.at <= clock_for(conn, simulation)
        if not valid:
            raise ApiError(409, "invalid_progress", "Checkpoint a completed observation step in the active phase.")
        conn.execute(update(simulations).where(simulations.c.collector_id == simulation.collector_id).values(progress_at=body.at))
    return {"progressAt": timestamp(body.at)}


@writer_router.post("/heartbeat")
def heartbeat(request: Request):
    with writer_simulation(request) as (conn, simulation):
        clock = clock_for(conn, simulation)
        elapsed = int((clock - utc(simulation.history_end)).total_seconds())
        if simulation.state != "running" or elapsed % HEARTBEAT_STEP or not reachable(simulation.scenario, elapsed):
            raise ApiError(409, "invalid_heartbeat", "Send a heartbeat on a reachable live heartbeat step.")
        conn.execute(update(simulations).where(simulations.c.collector_id == simulation.collector_id)
                     .values(last_contact_at=clock, last_heartbeat_at=clock))
    return {"lastHeartbeatAt": timestamp(clock)}


@writer_router.post("/finish")
def finish_simulation(request: Request):
    with writer_simulation(request) as (conn, simulation):
        profile = profile_for(simulation)
        live = simulation.state == "running"
        cutoff = profile.cutoff if live else profile.history_end
        if (simulation.progress_at is None or utc(simulation.progress_at) != cutoff or clock_for(conn, simulation) != cutoff
                or stored_count(conn, simulation) != profile.expected_count(live=live)):
            raise ApiError(409, "simulation_incomplete", "Acknowledge every expected observation before completing the phase.")
        set_state(conn, simulation, "completed" if live else "ready", imported=True)
        return simulation_status(conn, require_simulation(conn, simulation.household_id, simulation.run_id))


@writer_router.post("/failure")
def fail_simulation(request: Request):
    with writer_simulation(request) as (conn, simulation):
        set_state(conn, simulation, "failed")
    return {"state": "failed"}
