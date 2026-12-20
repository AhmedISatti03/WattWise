"""Local demonstration over real account sessions and stored synthetic readings."""

import json
from datetime import datetime, time, timedelta
from typing import Literal
from urllib.error import URLError
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, or_, select

from .accounts import Session, SessionMutation, session_record
from .api_errors import ApiError
from .assistant_evaluation import MODEL, ollama
from .dashboard import overview_data
from .household_settings import owned_household
from .ingestion_models import utc
from .ingestion_tables import readings, runs
from .reading_queries import json_response, reading_snapshot
from .simulation_tables import simulations

router = APIRouter(prefix="/api/v1/households/{household_id}/local-demo")
Selection = Literal["week", "day"]
INTENTS = ["usage", "cost", "forecast", "budget", "appliances", "official_bill", "unsupported"]
INTENT_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["intent"],
                 "properties": {"intent": {"type": "string", "enum": INTENTS}}}


def classify(body):
    completion = ollama("chat", {
        "model": MODEL, "stream": False, "think": False, "format": INTENT_SCHEMA, "keep_alive": "20m",
        "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 32, "num_batch": 64},
        "messages": [{"role": "system", "content":
                      "Classify the WattWise question in English or Turkish. Use usage for energy in kWh, "
                      "cost for spending, forecast for predicted cost, budget for remaining or excess, "
                      "appliances for device ranking, official_bill for supplier bills, unsupported for "
                      "other households, control, unrelated requests, or dates outside the selection."},
                     {"role": "user", "content": f"Selection: {body.selection}. Question: {body.message}"}],
    })
    return json.loads(completion["message"]["content"])["intent"]


class DemoQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=4000)
    locale: Literal["en", "tr"] = "en"
    selection: Selection = "week"


def snapshot(request, household_id, session, selection):
    with reading_snapshot(request) as conn:
        home = owned_household(conn, household_id, session.account_id)
        run = conn.execute(
            select(runs).outerjoin(simulations, and_(simulations.c.household_id == runs.c.household_id,
                                                      simulations.c.run_id == runs.c.run_id))
            .where(runs.c.household_id == home.id,
                   or_(simulations.c.state.is_(None), simulations.c.state != "reset"),
                   select(readings.c.id).where(readings.c.collector_id == runs.c.collector_id,
                                                readings.c.run_key == runs.c.run_id).exists())
            .order_by(runs.c.clock_at.desc(), runs.c.run_id).limit(1)
        ).mappings().one_or_none()
    if run is None:
        raise ApiError(404, "demo_readings_missing", "This household has no stored synthetic readings yet.")
    clock = utc(run.clock_at)
    zone = ZoneInfo(home.timezone)
    local = clock.astimezone(zone)
    if selection == "day":
        end = datetime.combine(local.date(), time.min, zone)
        start = datetime.combine(local.date() - timedelta(days=1), time.min, zone)
    else:
        start = datetime.combine(local.date() - timedelta(days=local.weekday()), time.min, zone)
        end = clock
        if start == end:
            start -= timedelta(days=7)
    return overview_data(request, household_id, session, start, end, run_id=run.run_id)


@router.get("/overview")
def demo_overview(request: Request, household_id: str, session: Session, selection: Selection = "week"):
    return json_response(snapshot(request, household_id, session, selection))


def render(intent, data, tr):
    if intent == "appliances":
        metric = max((row for row in data["contributions"]["appliances"] if row["value"] is not None),
                     key=lambda row: row["value"], default=None)
        if metric:
            text = (f"İzlenen cihazların en yüksek tüketimi: {metric['name']}, {metric['value']:.2f} kWh."
                    if tr else f"Highest recorded usage among monitored appliances: {metric['name']}, {metric['value']:.2f} kWh.")
            return text, metric
    if intent == "budget":
        warning = data["budgetWarning"]
        evidence = warning["evidence"]
        remaining, excess = warning["remainingBudget"], evidence["projectedExcess"]
        if remaining is not None:
            text = (f"Kalan bütçe {remaining:.2f} TL." if tr else f"Remaining budget: {remaining:.2f} TRY.")
            if excess is not None:
                text += (f" Tahmini bütçe aşımı {excess:.2f} TL." if tr else f" Projected overspend: {excess:.2f} TRY.")
            return text, {"value": remaining, "unit": "TRY", "period": warning["period"],
                          "asOf": warning["asOf"], "projectedExcess": excess}
    if intent == "usage":
        metric = data["selectedPeriodEnergy"]
        if metric["value"] is not None:
            return ((f"Seçili dönemde hane elektrik tüketimi {metric['value']:.2f} kWh." if tr else
                     f"Household electricity usage for the selected period: {metric['value']:.2f} kWh."), metric)
    if intent in {"cost", "forecast", "official_bill"}:
        metric = data["cost" if intent == "cost" else "forecast"]
        if metric["value"] is not None:
            if intent == "cost":
                text = (f"Bu fatura döneminin tahmini enerji maliyeti {metric['value']:.2f} TL." if tr else
                        f"Estimated energy-only cost so far this billing cycle: {metric['value']:.2f} TRY.")
            else:
                text = (f"Dönem sonu enerji bedeli tahmini {metric['value']:.2f} TL." if tr else
                        f"End-of-cycle energy-only cost forecast: {metric['value']:.2f} TRY.")
                if intent == "official_bill":
                    text = ("Resmî fatura mevcut değil. " if tr else "The official bill is unavailable. ") + text
            return text, metric
    return ("Bu soru için seçili hane verisi mevcut değil." if tr else
            "The selected household data cannot answer this question.", None)


@router.post("/chat")
def chat(request: Request, household_id: str, body: DemoQuestion, session: SessionMutation):
    data = snapshot(request, household_id, session, body.selection)
    try:
        intent = classify(body)
    except (URLError, OSError, ValueError, KeyError, TypeError) as error:
        raise ApiError(503, "assistant_unavailable", "Ollama could not answer. The dashboard is still available.") from error
    # Recheck the real session before returning any owned values after the model call.
    current = session_record(request)
    if current.token_hash != session.token_hash or current.account_id != session.account_id:
        raise ApiError(401, "session_required", "Sign in to continue.")
    reply, reference = render(intent if isinstance(intent, str) else "unsupported", data, body.locale == "tr")
    if reference and (reference.get("coverage") or {}).get("status") == "partial":
        reply += (" Yalnızca verisi bulunan aralıklar dahil." if body.locale == "tr" else
                  " Only intervals with supported readings are included.")
    return json_response({"answerText": reply, "reference": reference, "meta": data["meta"]})
