"""Read-only energy costs, daily baseline forecasts and shared warning evidence."""
from datetime import UTC, datetime, time
from decimal import Decimal, localcontext
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query, Request

from .accounts import Session
from .api_errors import ApiError
from .transport import OffsetTimestamp
from .household_settings import invalid_field
from .ingestion_models import timestamp, utc
from .reading_queries import RunFilter, coverage_edges, json_response, ordered_range, reading_snapshot

router = APIRouter(prefix="/api/v1/households/{household_id}", tags=["costs forecasts and warnings"])
ForecastMode = Annotated[Literal["baseline", "reference"], Query(alias="forecastMode")]
MINIMUM_DAYS = 7
REFERENCE_CYCLE = {"start": "2026-11-01T00:00:00+03:00", "endExclusive": "2026-12-01T00:00:00+03:00"}
REFERENCE_CUTOFF = datetime.fromisoformat("2026-11-19T23:59:00+03:00")


def instant(value):
    return utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


def interval(start, end):
    return {"start": timestamp(start), "endExclusive": timestamp(end)}


def metric(value=None, unit="TRY", classification="estimated_energy_cost", reason=None, **fields):
    return {"value": value, "unit": unit, "classification": classification, "unavailableReason": reason,
            "explanation": None if reason is None else reason.replace("_", " ") + ".", **fields}


def tariff_reason(tariff, start, end):
    if tariff is None:
        return "tariff_missing"
    if instant(tariff["effectiveFrom"]) > start or (tariff["effectiveUntilExclusive"] is not None
            and instant(tariff["effectiveUntilExclusive"]) < end):
        return "tariff_period_mismatch"
    return None


def warning_for(home, meta, cost, forecast, budget):
    cycle = home.billing_cycle
    reason = "billing_cycle_missing" if cycle is None else "budget_missing" if home.budget is None else cost["unavailableReason"]
    if reason is None and cost["coverage"]["status"] != "complete":
        reason = "coverage_incomplete"
    remaining = None if reason else budget["value"] - cost["value"]
    forecast_reason = None
    if reason is None:
        if forecast["period"] != cycle:
            forecast_reason = "forecast_period_mismatch"
        elif forecast["unit"] != "TRY" or forecast["chargeBasis"] != "energy_only":
            forecast_reason = "forecast_basis_mismatch"
        elif forecast["settingsRevision"] != home.revision or forecast["readingRevisions"] != meta["readingRevisions"]:
            forecast_reason = "forecast_revision_mismatch"
        elif forecast["sampleRunId"] != meta["sampleRunId"]:
            forecast_reason = "forecast_source_mismatch"
        elif forecast["isStale"]:
            forecast_reason = "forecast_stale"
        elif not forecast["eligible"] or forecast["value"] is None:
            forecast_reason = forecast["unavailableReason"] or "forecast_unavailable"
        elif forecast["value"] < cost["value"]:
            forecast_reason = "forecast_cutoff_outdated"
    actual_over = reason is None and cost["value"] > budget["value"]
    comparison_reason = reason or forecast_reason
    projected = None if comparison_reason else forecast["value"]
    difference = None if projected is None else projected - budget["value"]
    state = ("actual_over" if actual_over else "unavailable" if comparison_reason else
             "forecast_over" if difference > 0 else "at_target" if difference == 0 else "on_track")
    active = state in ("actual_over", "forecast_over")
    identity = f"{home.id}:{meta['sampleRunId']}:{cycle}:{state}"
    warning_id = str(uuid5(NAMESPACE_URL, identity)) if active else None
    forecast_identity = (forecast["methodId"], forecast["methodVersion"], forecast["calculatedAt"],
                         forecast["asOf"], forecast["value"], forecast["totalEnergyKwh"], forecast["fixtureExpectation"])
    evidence_id = str(uuid5(NAMESPACE_URL, identity + f":{meta['asOf']}:{home.revision}:{meta['readingRevisions']}:{forecast_identity}"))
    evidence = {"evidenceId": evidence_id, "householdId": home.id, "sampleRunId": meta["sampleRunId"],
                "sourceType": meta["sourceType"], "period": cycle, "asOf": meta["asOf"],
                "settingsRevision": home.revision, "readingRevisions": meta["readingRevisions"],
                "chargeBasis": "energy_only", "unit": "TRY", "spendingToDate": cost["value"],
                "spendingPeriod": cost["period"], "coverage": cost["coverage"], "budget": budget["value"],
                "remainingBudget": remaining, "projectedCost": projected,
                "projectedExcess": max(difference, Decimal(0)) if difference is not None else None,
                "actualExcess": cost["value"] - budget["value"] if actual_over else None,
                "forecastCalculatedAt": forecast["calculatedAt"], "forecastMethodId": forecast["methodId"],
                "forecastMethodVersion": forecast["methodVersion"], "forecastAsOf": forecast["asOf"],
                "fixtureExpectation": forecast["fixtureExpectation"]}
    return {"warningId": warning_id, "active": active, "state": state, "period": cycle,
            "asOf": meta["asOf"], "unit": "TRY", "chargeBasis": "energy_only",
            "remainingBudget": remaining, "projectedDifference": difference,
            "forecastCalculatedAt": forecast["calculatedAt"],
            "unavailableReason": None if actual_over else comparison_reason,
            "forecastUnavailableReason": forecast_reason,
            "explanation": "Spending already exceeds the budget." if actual_over else
                           comparison_reason.replace("_", " ") + "." if comparison_reason else
                           "Projected difference uses the matching daily forecast; it is not remaining budget.",
            "evidence": evidence}


def build_finance(conn, home, clock, monitor, run_id, meta, mode="baseline"):
    # Import locally to retain a single shared snapshot without circular module initialization.
    from .dashboard import aggregate
    zone = ZoneInfo(home.timezone)
    cycle = home.billing_cycle
    start = instant(cycle["start"]) if cycle else None
    end = instant(cycle["endExclusive"]) if cycle else None
    cutoff = min(clock, end) if end else clock
    accrued_period = interval(start, cutoff) if start is not None and cutoff > start else None
    amount = None
    if accrued_period is not None:
        amount, _ = aggregate(conn, monitor, run_id, [start, cutoff])
    coverage = amount["coverage"] if amount else {"status": "none", "gaps": [accrued_period] if accrued_period else []}
    observed = amount["value"] if amount else None
    reason = ("billing_cycle_missing" if cycle is None else "cycle_not_started" if cutoff <= start else
              "household_monitor_missing" if monitor is None else "no_readings" if observed is None else None)
    monetary_reason = reason or tariff_reason(home.tariff, start, cutoff)
    rate = Decimal(home.tariff["ratePerKwh"]) if home.tariff else None
    cost = metric(None if monetary_reason else observed * rate, reason=monetary_reason,
                  period=accrued_period, chargeBasis="energy_only", observedEnergyKwh=observed,
                  coverage=coverage, settingsRevision=home.revision,
                  excludedComponents=["other_invoice_charges"],
                  tariffVersion=f"household-settings-{home.revision}" if home.tariff else None,
                  asOf=timestamp(cutoff))
    if monetary_reason is None:
        cost["explanation"] = ("Estimated energy-only cost; excludes other invoice charges." if coverage["status"] == "complete"
                               else "Estimated cost of supported recorded intervals only; coverage is incomplete.")
    budget = metric(Decimal(home.budget["value"]) if home.budget else None,
                    classification="user_target", reason=None if home.budget else "budget_missing",
                    period=cycle, chargeBasis="energy_only")
    forecast = {**metric(classification="forecast", reason=reason or "insufficient_history", period=cycle),
                "chargeBasis": "energy_only", "eligible": False, "energyEligible": False,
                "energyUnavailableReason": reason or "insufficient_history", "validDays": 0,
                "minimumValidDays": MINIMUM_DAYS, "calculatedAt": None, "asOf": None,
                "methodId": "recent-7-complete-days", "methodVersion": "baseline-v1-review",
                "historyPeriod": None, "historyDays": [], "observedEnergyKwh": None,
                "projectedEnergyKwh": None, "totalEnergyKwh": None, "projectedPeriod": None,
                "maturity": None, "isStale": False, "assumptions": [], "fixtureExpectation": False,
                "settingsRevision": home.revision, "readingRevisions": meta["readingRevisions"],
                "sampleRunId": run_id, "excludedComponents": ["other_invoice_charges"]}
    if mode == "reference":
        if (meta["sourceType"] != "synthetic" or run_id != "WW-SYN-001" or cycle != REFERENCE_CYCLE
                or clock != REFERENCE_CUTOFF or observed != Decimal(260) or coverage["status"] != "complete"):
            raise invalid_field("forecastMode", "reference_fixture_mismatch",
                                "Reference mode requires the owned WW-SYN-001 November cycle, cutoff and 260 kWh of stored energy.")
        forecast.update(methodId="stipulated-reference", methodVersion="WW-SYN-001-v1", validDays=None,
                        calculatedAt=timestamp(clock), asOf=timestamp(clock), maturity="stipulated_not_validated",
                        fixtureExpectation=True, observedEnergyKwh=observed, projectedEnergyKwh=Decimal(190),
                        totalEnergyKwh=Decimal(450), projectedPeriod=interval(clock, end), energyEligible=True,
                        energyUnavailableReason=None,
                        assumptions=["Explicit WW-SYN-001 fixture expectation: 450 kWh, not a baseline or ML calculation."])
    elif reason is None and clock < end:
        midnight = datetime.combine(clock.astimezone(zone).date(), time.min, zone).astimezone(UTC)
        if midnight > start:
            try:
                history_edges = coverage_edges(start, midnight, zone, "day")
            except ApiError:
                elapsed, days = None, []
                forecast.update(energyUnavailableReason="cycle_range_unsupported", unavailableReason="cycle_range_unsupported")
            else:
                elapsed, days = aggregate(conn, monitor, run_id, history_edges)
            valid = [d for d in days if d["coverage"]["status"] == "complete"
                     and instant(d["start"]).astimezone(zone).time() == time.min
                     and instant(d["endExclusive"]).astimezone(zone).time() == time.min]
            forecast["validDays"] = min(len(valid), MINIMUM_DAYS)
            if elapsed is not None and elapsed["coverage"]["status"] != "complete":
                forecast.update(energyUnavailableReason="coverage_incomplete", unavailableReason="coverage_incomplete")
            elif len(valid) >= MINIMUM_DAYS:
                used = valid[-MINIMUM_DAYS:]
                remaining_days = (end.astimezone(zone).date() - midnight.astimezone(zone).date()).days
                projected = sum((d["value"] for d in used), Decimal(0)) / MINIMUM_DAYS * remaining_days
                forecast.update(energyEligible=True, energyUnavailableReason=None,
                                calculatedAt=timestamp(midnight), asOf=timestamp(midnight), maturity="unreviewed",
                                historyPeriod={"start": used[0]["start"], "endExclusive": used[-1]["endExclusive"]},
                                historyDays=[{k:d[k] for k in ("start", "endExclusive", "value")} for d in used],
                                observedEnergyKwh=elapsed["value"], projectedEnergyKwh=projected,
                                totalEnergyKwh=elapsed["value"] + projected, projectedPeriod=interval(midnight, end),
                                assumptions=["Latest seven complete valid days in the cycle continue at their mean daily energy.",
                                             "Daily household-midnight snapshot; intraday readings are excluded from this forecast.",
                                             "Freshness/maturity and monetary presentation policies remain review items."])
    elif cycle is not None and clock >= end:
        forecast.update(energyUnavailableReason="cycle_completed", unavailableReason="cycle_completed")
    if forecast["energyEligible"]:
        money_reason = tariff_reason(home.tariff, start, end)
        forecast.update(value=None if money_reason else forecast["totalEnergyKwh"] * rate,
                        eligible=money_reason is None, unavailableReason=money_reason,
                        explanation="WW-SYN-001 stipulated fixture expectation; energy-only, not an official bill." if mode == "reference" else
                                    "Daily baseline estimate; excludes other invoice charges." if money_reason is None else money_reason.replace("_", " ") + ".")
    if not forecast["energyEligible"]:
        forecast["explanation"] = forecast["unavailableReason"].replace("_", " ") + "."
    elif forecast["unavailableReason"]:
        forecast["explanation"] += " Monetary value unavailable: " + forecast["unavailableReason"].replace("_", " ") + "."
    warning = warning_for(home, meta, cost, forecast, budget)
    return {"cost": cost, "forecast": forecast, "budget": budget, "budgetPosition": {k:warning[k] for k in (
                "state", "projectedDifference", "unit", "period", "forecastCalculatedAt", "unavailableReason", "explanation")},
            "budgetWarning": warning}


def finance_snapshot(conn, request, household_id, account_id, run_id, mode):
    from .dashboard import context
    home, clock, registered, monitor, views, collector, latest, meta = context(conn, request, household_id, account_id, run_id)
    with localcontext() as decimal_context:
        decimal_context.prec = 660
        finance = build_finance(conn, home, clock, monitor, run_id, meta, mode)
    return meta, finance


@router.get("/costs")
@router.get("/billing-context")
@router.get("/forecast")
@router.get("/budget-warning")
@router.get("/budget-warning/evidence")
def get_finance(request: Request, household_id: str, session: Session,
                run_id: RunFilter = None, mode: ForecastMode = "baseline",
                start: OffsetTimestamp | None = None,
                end_exclusive: Annotated[OffsetTimestamp | None, Query(alias="endExclusive")] = None,
                device_id: Annotated[str | None, Query(alias="deviceId", max_length=128)] = None,
                cycle_start: Annotated[OffsetTimestamp | None, Query(alias="cycleStart")] = None,
                cycle_end: Annotated[OffsetTimestamp | None, Query(alias="cycleEndExclusive")] = None):
    with reading_snapshot(request) as conn:
        meta, finance = finance_snapshot(conn, request, household_id, session.account_id, run_id, mode)
        if cycle_start is not None or cycle_end is not None:
            cycle = finance["forecast"]["period"]
            if (cycle is None or cycle_start is None or cycle_end is None
                    or utc(cycle_start) != instant(cycle["start"]) or utc(cycle_end) != instant(cycle["endExclusive"])):
                raise invalid_field("cycleStart", "cycle_mismatch", "The requested cycle must match the saved household cycle.")
        if request.url.path.endswith("/costs"):
            if start is None and end_exclusive is None and device_id is None:
                return json_response({"meta": meta, "cost": finance["cost"]})
            if start is None or end_exclusive is None:
                raise invalid_field("start", "period_required", "Supply both start and endExclusive for selected-period costs.")
            left, right = ordered_range(start, end_exclusive)
            from .dashboard import aggregate, context
            home, clock, registered, monitor, *unused = context(conn, request, household_id, session.account_id, run_id)
            if right > clock:
                raise invalid_field("endExclusive", "future_period", "Select a period ending at or before the source clock.")
            if device_id is not None:
                monitor = next((d for d in registered if d.id == device_id), None)
                if monitor is None:
                    raise ApiError(404, "not_found", "Device not found in this source.")
            amount, _ = aggregate(conn, monitor, run_id, coverage_edges(left, right, ZoneInfo(home.timezone), "day"))
            coverage = amount["coverage"] if amount else {"status": "none", "gaps": [interval(left, right)]}
            value = amount["value"] if amount else None
            reason = "no_readings" if value is None else tariff_reason(home.tariff, left, right)
            with localcontext() as decimal_context:
                decimal_context.prec = 660
                cost = metric(None if reason else value * Decimal(home.tariff["ratePerKwh"]), reason=reason,
                              period=interval(left, right), observedEnergyKwh=value, coverage=coverage,
                              chargeBasis="energy_only", excludedComponents=["other_invoice_charges"],
                              settingsRevision=home.revision,
                              explanation=reason.replace("_", " ") + "." if reason else
                                          "Estimated cost of supported counter intervals; inspect coverage; excludes other invoice charges.")
            return json_response({"meta": meta, "cost": cost})
    if request.url.path.endswith("/forecast"):
        return json_response({"meta": meta, "forecast": finance["forecast"]})
    if request.url.path.endswith("/budget-warning/evidence"):
        return json_response({"meta": meta, "evidence": finance["budgetWarning"]["evidence"]})
    if request.url.path.endswith("/budget-warning"):
        return json_response({"meta": meta, "budgetWarning": finance["budgetWarning"]})
    return json_response({"meta": meta, **finance})
