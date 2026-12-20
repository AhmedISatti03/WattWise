from base64 import urlsafe_b64decode, urlsafe_b64encode
from bisect import bisect_right
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal, localcontext
import hmac
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import simplejson as json
from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import Connection, and_, or_, select, text
from sqlalchemy.engine import RowMapping

from .accounts import Session
from .api_errors import ApiError
from .household_settings import invalid_field, owned_household
from .ingestion_models import RunId, encode, timestamp, utc
from .ingestion_registry import collector_view, device_view, metadata
from .ingestion_tables import CURSOR_KEY, collectors, devices, readings, runs
from .simulation_tables import simulations
from .transport import OffsetTimestamp

router = APIRouter(prefix="/api/v1/households/{household_id}", tags=["stored readings"])
RunFilter = Annotated[RunId | None, Query(alias="sampleRunId")]
DeviceFilter = Annotated[str, Query(alias="deviceId", min_length=1, max_length=128)]
EndFilter = Annotated[OffsetTimestamp, Query(alias="endExclusive")]
Resolution = Literal["hour", "day"]


@contextmanager
def reading_snapshot(request: Request):
    with request.app.state.engine.connect() as conn:
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN")
        else:
            conn.execution_options(isolation_level="REPEATABLE READ")
        yield conn


def json_response(body: dict) -> Response:
    return Response(encode(body), media_type="application/json")


def require_run(conn: Connection, household_id: str, run_id: str) -> RowMapping:
    reset = select(simulations.c.run_id).where(simulations.c.household_id == runs.c.household_id,
                                               simulations.c.run_id == runs.c.run_id, simulations.c.state == "reset")
    row = conn.execute(select(runs).where(runs.c.household_id == household_id, runs.c.run_id == run_id,
                                          ~reset.exists())).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "not_found", "Synthetic run not found.")
    return row


def read_stream(conn: Connection, household_id: str, device_id: str, run_id: str | None):
    device = conn.execute(select(devices, collectors.c.source).join(collectors)
                          .where(devices.c.id == device_id, collectors.c.household_id == household_id)).mappings().one_or_none()
    if device is None:
        raise ApiError(404, "not_found", "Device not found.")
    if device.source == "synthetic" and run_id is None:
        raise invalid_field("sampleRunId", "run_required", "Select a single synthetic run for this device.")
    if run_id is not None:
        run = require_run(conn, household_id, run_id)
        if device.collector_id != run.collector_id:
            raise ApiError(404, "not_found", "Device not found in this synthetic run.")
    return device, select(readings).where(readings.c.device_id == device.id, readings.c.run_key == (run_id or ""))


def ordered_range(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    try:
        start, end = utc(start), utc(end)
        if start < end:
            return start, end
    except (OverflowError, ValueError):
        pass
    raise invalid_field("endExclusive", "invalid_range", "Choose a valid end instant after the start.")


def to_cursor(key: bytes, scope: list, row: RowMapping) -> str:
    payload = encode([*scope, timestamp(row.observed_at), row.id]).encode()
    signature = hmac.digest(key, payload, "sha256")
    return urlsafe_b64encode(signature + payload).decode().rstrip("=")


def from_cursor(key: bytes, scope: list, cursor: str) -> tuple[datetime, str]:
    try:
        decoded = urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        signature, payload = decoded[:32], decoded[32:]
        if hmac.compare_digest(signature, hmac.digest(key, payload, "sha256")):
            *supplied_scope, observed_at, reading_id = json.loads(payload)
            if supplied_scope == scope:
                return datetime.fromisoformat(observed_at), reading_id
    except (ValueError, TypeError):
        pass
    raise invalid_field("cursor", "invalid_cursor", "Use a cursor from this household, device, run and time range.")


def reading_view(row: RowMapping, source: str) -> dict:
    raw = json.loads(row.payload, use_decimal=True)
    evidence = raw["reset_evidence"]
    return {"readingId": row.id, "eventId": row.event_id, "collectorId": row.collector_id, "deviceId": row.device_id,
            "scope": raw["measurement_scope"], "sourceType": source, "sampleRunId": raw["sample_run_id"],
            "deviceMeasuredAt": raw["device_measured_at"], "collectedAt": raw["collected_at"],
            "observedAt": timestamp(row.observed_at), "receivedAt": timestamp(row.received_at),
            "timestampBasis": raw["timestamp_basis"], "powerW": raw["power_w"],
            "energyImportTotalKwh": raw["energy_import_total_kwh"], "counterEpoch": row.epoch,
            "qualityFlags": raw["quality_flags"], "resetEvidence": None if evidence is None else {
                "kind": evidence["kind"], "previousEventId": evidence["previous_event_id"],
            }}


@router.get("/readings")
def list_readings(request: Request, household_id: str, session: Session, device_id: DeviceFilter,
                  start: OffsetTimestamp, end_exclusive: EndFilter, run_id: RunFilter = None,
                  limit: Annotated[int, Query(ge=1, le=1000)] = 100,
                  cursor: Annotated[str | None, Query(max_length=1024, pattern=r"^[A-Za-z0-9_-]+$")] = None):
    start, end = ordered_range(start, end_exclusive)
    scope = [household_id, device_id, run_id, timestamp(start), timestamp(end)]
    with reading_snapshot(request) as conn:
        owned_household(conn, household_id, session.account_id)
        device, stream = read_stream(conn, household_id, device_id, run_id)
        key = conn.scalar(text("SELECT value FROM service_state WHERE key = :key"), {"key": CURSOR_KEY}).encode()
        query = stream.where(readings.c.observed_at >= start, readings.c.observed_at < end)
        if cursor is not None:
            at, reading_id = from_cursor(key, scope, cursor)
            query = query.where(or_(readings.c.observed_at > at,
                                    and_(readings.c.observed_at == at, readings.c.id > reading_id)))
        data = conn.execute(query.order_by(readings.c.observed_at, readings.c.id).limit(limit + 1)).mappings().all()
        items = [reading_view(row, device.source) for row in data[:limit]]
        next_cursor = to_cursor(key, scope, data[limit - 1]) if len(data) > limit else None
    return json_response({"meta": {**metadata(request), "readingRevision": device.reading_revision},
                          "items": items, "nextCursor": next_cursor})


@router.get("/devices")
def list_devices(request: Request, household_id: str, session: Session, run_id: RunFilter = None):
    with reading_snapshot(request) as conn:
        owned_household(conn, household_id, session.account_id)
        collector_query = select(collectors).where(collectors.c.household_id == household_id)
        device_query = select(devices, collectors.c.source, readings.c.observed_at, readings.c.received_at)
        latest = (select(readings.c.id).where(readings.c.device_id == devices.c.id, readings.c.run_key == (run_id or ""))
                  .order_by(readings.c.observed_at.desc()).limit(1).correlate(devices).scalar_subquery())
        device_query = device_query.select_from(devices.join(collectors).outerjoin(readings, readings.c.id == latest))
        device_query = device_query.where(collectors.c.household_id == household_id)
        if run_id is not None:
            run = require_run(conn, household_id, run_id)
            collector_query = collector_query.where(collectors.c.id == run.collector_id)
            device_query = device_query.where(devices.c.collector_id == run.collector_id)
        collector_rows = conn.execute(collector_query.limit(2)).mappings().all()
        registered = conn.execute(device_query.order_by(devices.c.scope.desc(), devices.c.name, devices.c.id)).mappings()
        items = [{**device_view(row, row.source), "lastReadingAt": timestamp(row.observed_at),
                  "lastReceivedAt": timestamp(row.received_at)} for row in registered]
        if run_id is not None:
            # Keep registration fields, adding state from the overview's clock.
            from .dashboard import context
            *_, views, operational_collector, latest_rows, meta = context(
                conn, request, household_id, session.account_id, run_id)
            by_id = {view["deviceId"]: view for view in views}
            items = [{**item, **by_id[item["deviceId"]]} for item in items]
            collector = collector_view(collector_rows[0]) if len(collector_rows) == 1 else None
            if collector is not None and operational_collector is not None:
                collector.update(operational_collector)
            return {"meta": meta, "devices": items, "collector": collector}
    collector = collector_view(collector_rows[0]) if len(collector_rows) == 1 else None
    return {"meta": {**metadata(request), "sampleRunId": run_id}, "devices": items, "collector": collector}


@dataclass
class Coverage:
    start: datetime
    end: datetime
    covered: timedelta = timedelta()
    value: Decimal = Decimal(0)
    last_end: datetime | None = None
    gaps: list[dict] = field(default_factory=list)

    def include(self, start: datetime, end: datetime, delta: Decimal):
        previous_end = self.last_end or self.start
        if start > previous_end:
            self.gaps.append({"start": timestamp(previous_end), "endExclusive": timestamp(start)})
        self.last_end = end
        self.covered += end - start
        self.value += delta

    def response(self) -> dict:
        status = "none" if not self.covered else "complete" if self.covered == self.end - self.start else "partial"
        last_end = self.last_end or self.start
        gaps = self.gaps.copy()
        if last_end < self.end:
            gaps.append({"start": timestamp(last_end), "endExclusive": timestamp(self.end)})
        return {"start": timestamp(self.start), "endExclusive": timestamp(self.end),
                "value": self.value if self.covered else None, "unit": "kWh",
                "coverage": {"status": status, "coveredSeconds": self.covered.total_seconds(), "gaps": gaps,
                             "reason": None if status == "complete" else "insufficient_interval_evidence",
                             "explanation": None if status == "complete" else "The gaps lack a compatible counter interval wholly inside this period."}}


def coverage_edges(start: datetime, end: datetime, zone: ZoneInfo, resolution: Resolution) -> list[datetime]:
    maximum = 31 if resolution == "hour" else 366
    if end - start > timedelta(days=maximum) and (
        resolution == "hour" or end.astimezone(zone).date() - start.astimezone(zone).date() > timedelta(days=maximum)
    ):
        raise invalid_field("endExclusive", "range_too_large", f"Use at most {maximum} days for {resolution} resolution.")
    edges = [start]
    step = timedelta(hours=1)
    while edges[-1] < end:
        if resolution == "hour":
            candidate = edges[-1] + min(step, end - edges[-1])
        else:
            local_date = edges[-1].astimezone(zone).date()
            if local_date >= end.astimezone(zone).date():
                candidate = end
            else:
                candidate = datetime.combine(local_date + timedelta(days=1), time.min, zone).astimezone(UTC)
        edges.append(min(candidate, end))
        if resolution == "day" and len(edges) > maximum + 1:
            raise invalid_field("endExclusive", "range_too_large", "Use at most 366 calendar-day buckets.")
    return edges


def calculate_coverage(counters, edges: list[datetime]) -> tuple[Coverage, list[Coverage]]:
    total = Coverage(edges[0], edges[-1])
    buckets = [Coverage(left, right) for left, right in zip(edges, edges[1:])]
    previous = None
    with localcontext() as context:
        # Accommodates the supported JSON number range without rounding ordinary counter differences or sums.
        context.prec = 660
        for current in counters:
            if previous is not None and previous.epoch == current.epoch:
                left, right = utc(previous.observed_at), utc(current.observed_at)
                delta = Decimal(current.energy_kwh) - Decimal(previous.energy_kwh)
                if delta >= 0:
                    total.include(left, right, delta)
                    bucket = buckets[bisect_right(edges, left) - 1]
                    if right <= bucket.end:
                        bucket.include(left, right, delta)
            previous = current
    return total, buckets


@router.get("/readings/coverage")
def reading_coverage(request: Request, household_id: str, session: Session, device_id: DeviceFilter,
                     start: OffsetTimestamp, end_exclusive: EndFilter, resolution: Resolution,
                     run_id: RunFilter = None):
    start, end = ordered_range(start, end_exclusive)
    with reading_snapshot(request) as conn:
        home = owned_household(conn, household_id, session.account_id)
        device, stream = read_stream(conn, household_id, device_id, run_id)
        try:
            edges = coverage_edges(start, end, ZoneInfo(home.timezone), resolution)
        except OverflowError as exc:
            raise invalid_field("endExclusive", "invalid_range", "Use a range that fits the household timezone.") from exc
        counters = conn.execute(stream.with_only_columns(readings.c.energy_kwh, readings.c.observed_at, readings.c.epoch)
                                .where(readings.c.energy_kwh.is_not(None), readings.c.observed_at >= start,
                                       readings.c.observed_at <= end).order_by(readings.c.observed_at))
        total, buckets = calculate_coverage(counters, edges)
    return json_response({"meta": {**metadata(request), "readingRevision": device.reading_revision},
                          "deviceId": device_id, "sampleRunId": run_id, "sourceType": device.source,
                          "resolution": resolution, "total": total.response(), "buckets": [b.response() for b in buckets]})
