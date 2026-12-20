"""Owned dashboard projections over the persisted #17 streams; no fixture reads."""
from datetime import UTC, datetime, time
from decimal import Decimal
from typing import Annotated
from zoneinfo import ZoneInfo

import simplejson as json
from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from .accounts import Session
from .api_errors import ApiError
from .household_settings import household_response, invalid_field, owned_household
from .ingestion_models import timestamp, utc
from .ingestion_registry import metadata
from .ingestion_tables import collectors, devices, readings
from .reading_queries import (EndFilter, Resolution, RunFilter, calculate_coverage, coverage_edges,
                              json_response, ordered_range, reading_snapshot, require_run)
from .simulation_routes import simulation_status
from .simulation_tables import simulations
from .transport import OffsetTimestamp

router = APIRouter(prefix="/api/v1/households/{household_id}", tags=["stored dashboard"])


def period(start, end):
    return {"start": timestamp(start), "endExclusive": timestamp(end)}


def metric(value=None, unit="kWh", classification="measured", reason=None, **extra):
    return {"value": value, "unit": unit, "classification": classification,
            "unavailableReason": reason,
            "explanation": None if reason is None else reason.replace("_", " ") + ".", **extra}


def aggregate(conn, device, run_id, edges):
    if device is None:
        return None, []
    counters = conn.execute(select(readings.c.energy_kwh, readings.c.observed_at, readings.c.epoch)
                            .where(readings.c.device_id == device.id, readings.c.run_key == (run_id or ""),
                                   readings.c.energy_kwh.is_not(None), readings.c.observed_at >= edges[0],
                                   readings.c.observed_at <= edges[-1]).order_by(readings.c.observed_at))
    total, buckets = calculate_coverage(counters, edges)
    return total.response(), [b.response() for b in buckets]


def energy(total, interval):
    if total is None:
        return metric(reason="household_monitor_missing", period=interval,
                      coverage={"status": "none", "gaps": [interval]})
    coverage = total["coverage"]
    return metric(total["value"], reason="no_readings" if total["value"] is None else None,
                  period=interval, coverage=coverage,
                  **({} if coverage["status"] == "complete" else {"explanation": "Only supported counter intervals are included; see coverage gaps."}))


def context(conn, request, household_id, account_id, run_id):
    home = owned_household(conn, household_id, account_id)
    managed = None
    if run_id is not None:
        run = require_run(conn, household_id, run_id)
        collector_query = select(collectors).where(collectors.c.id == run.collector_id)
        clock, source = utc(run.clock_at), "synthetic"
        managed = conn.execute(select(simulations).where(simulations.c.household_id == household_id,
                                                         simulations.c.run_id == run_id)).mappings().one_or_none()
    else:
        collector_query = select(collectors).where(collectors.c.household_id == household_id,
                                                   collectors.c.source == "physical_device")
        clock, source = datetime.now(UTC), "physical_device"
    collector_rows = conn.execute(collector_query).mappings().all()
    ids = [c.id for c in collector_rows]
    registered = conn.execute(select(devices).where(devices.c.collector_id.in_(ids))
                              .order_by(devices.c.scope.desc(), devices.c.name, devices.c.id)).mappings().all()
    monitors = [d for d in registered if d.scope == "household"]
    if len(monitors) > 1:
        raise invalid_field("sampleRunId", "ambiguous_household_monitor", "Select a source with exactly one household monitor.")
    statuses = simulation_status(conn, managed) if managed is not None else None
    status_by_id = {d["deviceId"]: d for d in statuses["devices"].values()} if statuses else {}
    views, latest = [], {}
    for device in registered:
        row = conn.execute(select(readings).where(readings.c.device_id == device.id,
                                                 readings.c.run_key == (run_id or ""), readings.c.observed_at <= clock)
                           .order_by(readings.c.observed_at.desc()).limit(1)).mappings().one_or_none()
        latest[device.id] = row
        state = status_by_id.get(device.id, {}).get("status", "unknown" if row else "unavailable")
        reason = None if state == "reporting" else "no_readings" if row is None else "stale_reading" if state == "stale" else "freshness_not_configured"
        views.append({"deviceId": device.id, "name": device.name, "scope": device.scope, "status": state,
                      "lastReadingAt": timestamp(row.observed_at) if row else None,
                      "lastReceivedAt": timestamp(row.received_at) if row else None,
                      "sourceType": source, "readingRevision": device.reading_revision,
                      "unavailableReason": reason, "explanation": None if reason is None else reason.replace("_", " ") + "."})
    collector = None
    if statuses:
        c = statuses["collector"]
        collector = {"collectorId": managed.collector_id,
                     "status": {"reachable": "reporting", "waiting": "unknown"}.get(c["status"], c["status"]),
                     "lastContactAt": c["lastContactAt"], "pendingCount": None, "pendingCountReportedAt": None,
                     "explanation": "Queue depth is not reported by the simulator."}
    elif len(collector_rows) == 1:
        collector = {"collectorId": collector_rows[0].id, "status": "unknown",
                     "lastContactAt": timestamp(collector_rows[0].last_contact_at),
                     "pendingCount": None, "pendingCountReportedAt": None,
                     "explanation": "No approved freshness profile for this source."}
    meta = {**metadata(request), "householdId": household_id, "sourceType": source, "sample": source == "synthetic",
            "sampleLabel": "Simulated readings stored through ingestion; not physical measurements" if source == "synthetic" else "",
            "sampleRunId": run_id, "timezone": home.timezone, "asOf": timestamp(clock),
            "generatedAt": timestamp(datetime.now(UTC)), "settingsRevision": home.revision,
            "readingRevisions": {d.id: d.reading_revision for d in registered}}
    return home, clock, registered, monitors[0] if monitors else None, views, collector, latest, meta


@router.get("/device-status")
def device_status(request: Request, household_id: str, session: Session, run_id: RunFilter = None):
    with reading_snapshot(request) as conn:
        *_, views, collector, latest, meta = context(conn, request, household_id, session.account_id, run_id)
        return json_response({"meta": meta, "devices": views, "collector": collector})


def selected(conn, registered, monitor, run_id, edges, views):
    interval = period(edges[0], edges[-1])
    total, buckets = aggregate(conn, monitor, run_id, edges)
    household = energy(total, interval)
    complete = household["coverage"]["status"] == "complete"
    statuses = {v["deviceId"]: v["status"] for v in views}
    appliances = []
    for d in registered:
        if d.scope != "appliance":
            continue
        amount, _ = aggregate(conn, d, run_id, edges)
        item = energy(amount, interval)
        aligned = item["coverage"]["status"] == "complete"
        share = item["value"] / household["value"] * 100 if complete and aligned and household["value"] > 0 else None
        appliances.append({**item, "deviceId": d.id, "name": d.name, "status": statuses[d.id], "sharePercent": share})
    supported = complete and all(a["coverage"]["status"] == "complete" for a in appliances)
    remainder = household["value"] - sum((a["value"] for a in appliances), Decimal(0)) if supported else None
    reason = "coverage_incomplete" if not supported else "invalid_remainder" if remainder < 0 else None
    if reason:
        remainder = None
    other = metric(remainder, classification="calculated_remainder", reason=reason,
                   sharePercent=remainder / household["value"] * 100 if remainder is not None and household["value"] > 0 else None)
    trend = {"scope": "household", "unit": "kWh", "resolution": "day", "period": interval,
             "buckets": [{"start": b["start"], "endExclusive": b["endExclusive"], "value": b["value"],
                          "partialBucket": False,
                          "coverage": b["coverage"]} for b in buckets]}
    contributions = {"period": interval, "household": household, "appliances": appliances,
                     "other": other, "coverage": household["coverage"] if supported else {
                         "status": "partial" if household["value"] is not None else "none",
                         "gaps": [gap for item in [household, *appliances] for gap in item["coverage"]["gaps"]]}}
    return household, trend, contributions


@router.get("/overview")
@router.get("/consumption")
def overview(request: Request, household_id: str, session: Session, start: OffsetTimestamp,
             end_exclusive: EndFilter, resolution: Resolution = "day", run_id: RunFilter = None,
             device_id: Annotated[str | None, Query(alias="deviceId", max_length=128)] = None):
    start, end = ordered_range(start, end_exclusive)
    if device_id is not None and request.url.path.endswith("/overview"):
        raise invalid_field("deviceId", "use_consumption_detail", "Use the consumption endpoint for device detail.")
    with reading_snapshot(request) as conn:
        home, clock, registered, monitor, views, collector, latest, meta = context(conn, request, household_id, session.account_id, run_id)
        if end > clock:
            raise invalid_field("endExclusive", "future_period", "Choose a period ending at or before the source clock.")
        zone = ZoneInfo(home.timezone)
        try:
            edges = coverage_edges(start, end, zone, resolution)
        except (OverflowError, ValueError) as exc:
            raise invalid_field("start", "invalid_range", "Choose a range supported by the household timezone.") from exc
        selected_energy, trend, contributions = selected(conn, registered, monitor, run_id, edges, views)
        trend["resolution"] = resolution
        for bucket in trend["buckets"]:
            left = datetime.fromisoformat(bucket["start"].replace("Z", "+00:00")).astimezone(zone)
            right = datetime.fromisoformat(bucket["endExclusive"].replace("Z", "+00:00")).astimezone(zone)
            bucket["partialBucket"] = (left.time() != time.min or right.time() != time.min) if resolution == "day" else (left.minute != 0 or left.second != 0 or left.microsecond != 0 or right.minute != 0 or right.second != 0 or right.microsecond != 0)
        if device_id is not None:
            device = next((d for d in registered if d.id == device_id), None)
            if device is None:
                raise ApiError(404, "not_found", "Device not found in this source.")
            total, buckets = aggregate(conn, device, run_id, edges)
            selected_energy = energy(total, period(start, end))
            trend.update(scope=device.scope, deviceId=device.id)
            for target, bucket in zip(trend["buckets"], buckets):
                target.update(value=bucket["value"], coverage=bucket["coverage"])
        today_start = datetime.combine(clock.astimezone(zone).date(), time.min, zone).astimezone(UTC)
        today_total, _ = aggregate(conn, monitor, run_id, [today_start, clock]) if today_start < clock else (None, [])
        today = energy(today_total, period(today_start, clock))
        if today_start == clock:
            today.update(unavailableReason="no_elapsed_period", explanation="No elapsed interval in the current local day yet.")
        today["partialDay"] = True
        row = latest.get(monitor.id) if monitor is not None else None
        power = json.loads(row.payload, use_decimal=True)["power_w"] if row else None
        monitor_state = next((v["status"] for v in views if monitor and v["deviceId"] == monitor.id), "unavailable")
        current = metric(power, "W", observedAt=timestamp(row.observed_at) if row else None,
                         receivedAt=timestamp(row.received_at) if row else None, status=monitor_state,
                         reason="no_readings" if row is None else "measurement_unavailable" if power is None else None)
        if monitor_state == "stale":
            current["explanation"] = "Last recorded power; the device is stale at the source clock."
        cycle = home.billing_cycle
        setup = household_response(home).setupCompleteness.model_dump()
        result = {"meta": meta, "billingCycle": cycle, "setupCompleteness": setup, "currentPower": current,
                  "todayEnergy": today, "selectedPeriodEnergy": selected_energy, "trend": trend,
                  "contributions": contributions, "devices": views, "collector": collector,
                  "cost": metric(None, "TRY", "estimated_energy_cost", "cost_service_pending", period=None, chargeBasis="energy_only"),
                  "forecast": {**metric(None, "TRY", "forecast", "forecast_service_pending", period=cycle),
                               "eligible": False, "energyEligible": False, "energyUnavailableReason": "forecast_service_pending",
                               "validDays": None, "minimumValidDays": 7, "calculatedAt": None, "asOf": None,
                               "methodId": None, "methodVersion": None, "historyPeriod": None,
                               "observedEnergyKwh": None, "projectedEnergyKwh": None, "projectedPeriod": None,
                               "maturity": None, "isStale": False, "assumptions": []},
                  "budget": metric(Decimal(home.budget["value"]) if home.budget else None, "TRY", "user_target",
                                   None if home.budget else "budget_missing", period=cycle, chargeBasis="energy_only"),
                  "budgetPosition": {"state": "unavailable", "projectedDifference": None, "unit": "TRY", "period": cycle,
                                     "forecastCalculatedAt": None, "unavailableReason": "forecast_service_pending",
                                     "explanation": "Costs, forecasts and budget warnings are separate #45/#46 work."}}
    if device_id is not None or request.url.path.endswith("/consumption"):
        return json_response({"period": trend["period"], "coverage": selected_energy["coverage"],
                              **{k: result[k] for k in ("meta", "trend", "selectedPeriodEnergy", "contributions")
                                 if device_id is None or k != "contributions"}})
    return json_response(result)
