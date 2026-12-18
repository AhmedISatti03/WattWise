"""Read-only, loopback-only WattWise assistant demo backed by Ollama."""
import json
from collections import OrderedDict
from threading import Lock
from typing import Literal
from urllib.error import URLError
from urllib.request import Request as OllamaRequest, urlopen
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, field_validator

from .config import REPO_ROOT, Settings

MODEL = "qwen3.5:9b"
VERSION = "assistant-0.1-proposal"
SAMPLE = "ww-syn-001"
MISSING = "ww-syn-001-missing-tariff"
FIXTURES = REPO_ROOT / "docs/api/examples/assistant-v0.1"
APPLIANCES = {
    "washing-machine": ("washing machine", "Çamaşır makinesi"),
    "refrigerator": ("refrigerator", "Buzdolabı"),
    "television": ("television", "Televizyon"),
    "computer": ("computer", "Bilgisayar"),
}
PERIODS = {
    "week": ("01-household-summary.json", "the sample week", "örnek haftada"),
    "yesterday": ("25-yesterday.json", "the sample household’s yesterday", "örnek hanenin dünkü döneminde"),
    "month": ("26-month-to-date.json", "the sample month to date", "örnek ayın şu ana kadarki bölümünde"),
}
QUERIES = {
    "get_household_summary": ["household", "top", "appliance"],
    "get_billing_context": ["cost", "budget", "forecast"],
}
TOOLS = [{
    "type": "function", "function": {
        "name": name,
        "description": "Look up sample electricity usage." if name == "get_household_summary"
        else "Look up sample energy costs, billing-cycle budget status or forecast.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "enum": queries},
            "period": {"type": "string", "enum": [*PERIODS, "billing_cycle"]},
            "appliance": {"type": "string", "enum": [*APPLIANCES, "previous", "household"]},
        }, "required": ["query", "period"], "additionalProperties": False},
    },
} for name, queries in QUERIES.items()]


class DemoChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clientMessageId: UUID
    conversationId: UUID | None
    message: str
    locale: Literal["en", "tr"]

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        if not value.strip() or len(value) > 4000:
            raise ValueError("Enter a question of 1 to 4000 characters.")
        return value.strip()


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))["response"]


def choose_tool(message, previous):
    body = {
        "model": MODEL, "stream": False, "think": False, "keep_alive": "5m",
        "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 160},
        "messages": [{"role": "system", "content": (
            "Route English or Turkish questions about the sample WattWise household. "
            "For usage select household (total), top (highest appliance), or appliance (named device). "
            "For money select cost (energy cost for a device or the household), budget "
            "(current spending, limit or remaining), or forecast (whether the cycle will go over). "
            "Use week for this week or usage/cost with no period. Use yesterday for dün and month "
            "for this month or bu ay. Always use billing_cycle for budget and forecast questions "
            "about the current sample cycle. An explicitly different date is unsupported. "
            "Device aliases: washer or çamaşır makinesi=washing-machine, fridge or buzdolabı=refrigerator, "
            "TV or televizyon=television, laptop or bilgisayar=computer. "
            "For 'How much energy did the fridge use?' call get_household_summary with "
            "query=appliance, appliance=refrigerator, period=week. Each newly named appliance "
            "uses week by default, regardless of previous requests. Use appliance=household for total cost. "
            f"Previous subject and period: {previous}. For 'And what did it cost?' or "
            "'Peki maliyeti ne kadardı?', use cost with appliance=previous and the previous period "
            "if there is a previous subject. For unknown devices, unsupported dates, device control "
            "or unrelated questions do not call a tool. Never substitute a different device or date. "
            "The server writes the answer."
        )}, {"role": "user", "content": message}],
        "tools": TOOLS,
    }
    req = OllamaRequest("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(),
                        {"Content-Type": "application/json"})
    with urlopen(req, timeout=60) as response:
        calls = json.load(response)["message"].get("tool_calls", [])
    if len(calls) != 1:
        return None
    function = calls[0]["function"]
    arguments = function["arguments"]
    query, period = arguments.get("query"), arguments.get("period")
    appliance = arguments.get("appliance")
    if (query in QUERIES.get(function["name"], []) and period in (*PERIODS, "billing_cycle")
            and appliance in (*APPLIANCES, "previous", "household", None)):
        return query, period, appliance
    return None


def answer_question(intent, summaries, billing, previous, tr):
    query, period, appliance = intent or (None, None, None)
    if appliance == "previous" or (query == "cost" and appliance is None and previous):
        appliance, period = previous or (None, None)
    if query in {"household", "top", "appliance"} and period in summaries:
        data = summaries[period]
        _, en_period, tr_period = PERIODS[period]
        if query == "household":
            metric = data["household"]
            value = metric["value"]
            return ("answered", f"Hane {tr_period} {value} kWh elektrik kullandı." if tr
                    else f"The household used {value} kWh in {en_period}.", [metric], ("household", period))
        rows = data["appliances"]
        row = min(rows, key=lambda item: item["rank"], default=None) if query == "top" else next(
            (item for item in rows if item["deviceId"] == appliance), None)
        if row is None:
            return ("insufficient_data", "Bu dönem için cihaz bazında tüketim verisi yok." if tr
                    else "Appliance usage data is unavailable for that sample period.", [], None)
        device = row["deviceId"]
        en_name, tr_name = APPLIANCES[device]
        metric = row["energy"]
        value = metric["value"]
        if query == "top":
            text = (f"Örnek haftada en çok elektriği {tr_name.lower()} kullandı: {value} kWh."
                    if tr else f"The {en_name} used the most among monitored appliances in {en_period}: {value} kWh.")
        else:
            text = (f"{tr_name} {tr_period} {value} kWh elektrik kullandı." if tr
                    else f"The {en_name} used {value} kWh in {en_period}.")
        return "answered", text, [metric], (device, period)
    if query == "cost" and appliance in (*APPLIANCES, "household"):
        if period != "week":
            return ("insufficient_data", "Örnek maliyet verileri yalnızca örnek hafta için mevcut." if tr
                    else "Sample cost data is available for the sample week only.", [], None)
        en_name, tr_name = APPLIANCES.get(appliance, ("household", "Hane"))
        metric = billing["selectedCost"] if appliance == "household" else next(
            row["cost"] for row in billing["appliances"] if row["deviceId"] == appliance)
        value = metric["value"]
        if value is None:
            return ("insufficient_data", "Tarife bilgisi eksik olduğu için örnek haftanın maliyetini tahmin edemiyorum."
                    if tr else "I can’t estimate the cost for the sample week because the tariff is missing.",
                    [metric], (appliance, period))
        text = (f"{tr_name} için örnek haftanın tahmini enerji maliyeti {value} TL." if tr
                else f"The estimated energy-only cost for the {en_name} in the sample week was ₺{value}.")
        return "answered", text, [metric], (appliance, period)
    if query in {"budget", "forecast"} and period == "billing_cycle":
        budget, spent, remaining = (billing[key] for key in ("budget", "cycleCostToDate", "remainingBudget"))
        limit = budget["value"]
        if remaining["value"] is None:
            text = (f"Örnek fatura dönemi bütçesi {limit} TL. Tarife eksik olduğu için harcamayı, kalan bütçeyi veya dönem sonu maliyetini tahmin edemiyorum."
                    if tr else f"The sample billing-cycle budget is ₺{limit}. The tariff is missing, so I can’t estimate spending, the remaining budget or the end-of-cycle cost.")
            return "insufficient_data", text, [budget, remaining], None
        if query == "forecast":
            forecast = billing["forecastBudget"]
            projected, excess = forecast["projectedCost"], forecast["excess"]
            text = (f"Örnek dönem sonu enerji maliyeti tahmini {projected['value']} TL. Bu, {limit} TL bütçenin {excess['value']} TL üzerinde."
                    if tr else f"The sample end-of-cycle energy cost forecast is ₺{projected['value']}, which is ₺{excess['value']} over the ₺{limit} budget.")
            return "answered", text, [projected, excess, budget], None
        text = (f"Örnek fatura döneminde {limit} TL bütçenin tahmini {spent['value']} TL’si kullanıldı. Kalan bütçe {remaining['value']} TL."
                if tr else f"In the sample billing cycle, estimated energy spending is ₺{spent['value']} of the ₺{limit} budget, leaving ₺{remaining['value']}.")
        return "answered", text, [budget, spent, remaining], None
    return ("unsupported", "Örnek hanenin tüketimi, izlenen cihazlar, enerji maliyetleri veya fatura bütçesi hakkında soru sorabilirsin."
            if tr else "Ask about sample household usage, monitored appliances, energy costs or the billing-cycle budget.", [], None)


def demo_router(settings: Settings):
    router = APIRouter(prefix="/api/v1/demo/assistant")
    summaries = {period: fixture(filename)["data"] for period, (filename, _, _) in PERIODS.items()}
    tariffs = {
        SAMPLE: fixture("04-billing-context.json"),
        MISSING: fixture("10-missing-tariff.json"),
    }
    conversations = OrderedDict()
    replies = OrderedDict()
    lock = Lock()

    @router.post("/{fixture_id}/chat/messages")
    def chat(fixture_id: str, payload: DemoChatRequest, request: Request):
        req_id = request.state.request_id

        def fail(status, code, message, retryable=False):
            return JSONResponse({
                "meta": {"contractVersion": VERSION, "requestId": req_id},
                "error": {"code": code, "message": message, "retryable": retryable,
                          "retryAfterSeconds": None, "fieldErrors": []},
            }, status_code=status)

        origin = request.headers.get("origin")
        if (request.client is None or request.client.host not in {"127.0.0.1", "::1"}
                or (origin and origin not in settings.cors_origins)):
            return fail(403, "demo_local_only", "This assistant demo is available on the local laptop.")
        if fixture_id not in tariffs:
            return fail(404, "fixture_not_found", "The demo household does not exist.")
        with lock:
            key = (fixture_id, payload.clientMessageId)
            if key in replies:
                old, response = replies[key]
                if old != payload:
                    return fail(409, "message_conflict", "The message identifier is already in use.")
                return response
            conversation = payload.conversationId or uuid4()
            if payload.conversationId and (fixture_id, conversation) not in conversations:
                return fail(404, "conversation_not_found", "Start a new demo conversation.")
            scope = (fixture_id, conversation)
            previous = conversations.get(scope)
            try:
                intent = choose_tool(payload.message, previous)
            except (URLError, TimeoutError, OSError, ValueError, KeyError, TypeError):
                return fail(503, "assistant_unavailable",
                            "The local model is unavailable. Check Ollama and try again.", True)
            billing = tariffs[fixture_id]
            status, text, evidence, subject = answer_question(
                intent, summaries, billing["data"], previous, payload.locale == "tr")
            response = build_answer(req_id, payload.clientMessageId, conversation, payload.locale,
                                    status, text, evidence, billing["meta"])
            conversations[scope] = subject
            conversations.move_to_end(scope)
            replies[key] = (payload, response)
            if len(conversations) > 64:
                conversations.popitem(last=False)
            if len(replies) > 256:
                replies.popitem(last=False)
            return response

    def build_answer(request_id, client_id, conversation, locale, status, text, evidence, meta):
        references = []
        for metric in evidence:
            references.append({
                **metric, "kind": "metric", "sourceType": meta["sourceType"],
                "sampleRunId": meta["sampleRunId"], "settingsRevision": meta["settingsRevision"],
                "dataRevision": meta["dataRevision"], "calculatedAt": None, "observedAt": None,
                "receivedAt": None, "isStale": None, "limitations": [],
            })
        return {
            "messageId": str(uuid4()), "clientMessageId": str(client_id),
            "conversationId": str(conversation), "locale": locale, "status": status,
            "answerKind": "household_evidence" if references else "unsupported",
            "answerText": text, "meta": {**meta, "requestId": request_id}, "references": references,
            "limitations": list(dict.fromkeys(metric["explanation"] for metric in evidence if metric["explanation"])),
            "clarification": None,
        }

    return router
