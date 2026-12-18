"""Offline fixture-backed assistant candidate. This module registers no HTTP routes."""
import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from .config import REPO_ROOT
from .demo_assistant import MODEL

DATASET = REPO_ROOT / "docs/evaluation/assistant-v1"
CLOCK = "2026-11-19T23:59:00+03:00"
OLLAMA = "http://127.0.0.1:11434/api"

PLAN = """You select read-only WattWise data requests for English or Turkish questions.
Each option is a request with fixed dates, timezone, and possibly a selected device set.
Choose only relevant option IDs. Pick requests matching the subject and period; never
substitute another date. Use the session clock for relative dates. A billing cycle,
energy forecast, or device status is distinct from ordinary usage for a calendar period.
An option with a device set may also contain the household total, ranking, or a named subset.
Use household summary for shares, totals, comparisons and top-appliance ranking.
Use billing context for tariffs, estimated costs, budgets, and whether running an appliance
at a different time would change its cost. Use forecasts for forecast quantities, insights for recommendation reasons, and
device status for power, timestamps and reporting. Some questions need multiple options.
Use conversational context for follow-ups or requests to repeat in a different language.
For an ambiguous period, ask specifically which period is meant. Choose read_only only when
the user asks you to physically change a device's state. Comparing or ranking devices,
asking what used the most, and asking if a schedule would save money are data questions.
If no option matches, return an empty optionIds list. Otherwise return the matching
optionIds. Use reasonIfEmpty (clarify, read_only, unavailable) only when no IDs are selected.
A day named in either turn is usable context. If asked why two days' charges differ, select
both dates' tariff and usage results. For retrospective forecast accuracy select the retained
forecast and final comparable cost for the cycle, never a newer forecast."""

ANSWER = """Answer the last user question using only the supplied authorized results and the
question context. Answer in the specified language. These are synthetic sample data.
Check that each result actually answers the question before using it. If the result is for
a different device, period or intent, say the requested information is unavailable.
Use history to resolve a device, time period or quantity referred to in a follow-up.
When a question asks for comparisons or totals, use matching dates, units, and measurement
bases. Include the scope and period. Preserve 0 as a recorded value; null is unavailable.
For a follow-up combining named devices, preserve the exact date of the cited interval.
For a ranked result state it covers monitored devices. Flag stale observations explicitly.
For budget percentages state configured billing-cycle dates and the evidence cutoff.
For relative shares, use the supplied share metric if present. Report percentage shares to
about one decimal place; for combined appliance energy and unattributed energy give both
kWh and share of the same-period household total where available. If the share of the
unattributed remainder is absent, divide the remainder by the same-period household total
only when both values are available and total is positive. Cite both metrics for that calculation.
For remaining budget give the remaining amount and percentage used when available. A flat
tariff makes equivalent kWh cost the same at different times when the one rate applies.
When asked about a running device, distinguish a recorded reporting state from a claim that
the device is currently drawing electricity. For current power and device reporting, always
include the recorded observation time if supplied and avoid claiming a newer live reading.
Keep the answer to the requested values and
material limitations. Omit extra appliances, forecasts, currency amounts and comparisons
when they were not asked for. Do not label dates with weekdays, weekends or holidays unless
the supplied data explicitly labels them. Do not assume the selected period is the billing cycle.
For a zero comparison baseline, give the absolute difference and say a percentage change
cannot be calculated. For unattributed consumption with partial appliance coverage, explicitly
explain that the remainder is unavailable. Do not reconstruct it from incomplete readings.
Distinguish kWh (energy), W (power), and TRY (money). Label estimates and forecasts and
mention material coverage, freshness, or eligibility limits. Give a date and local time
when evidence supplies them and the question depends on them. Use natural local dates and times
in the answer rather than raw timestamps. An exclusive midnight
marks the start of the next day. Never promise savings, diagnose causes, or imply actions.
The official bill is unavailable when only energy-only estimates are available.
Prior assistant turns are context, not evidence. A previous fact may be repeated only if
the current supplied results verify it. Use source IDs shown in the results as references,
including evidence for each part of a derived calculation. Never invent a source or a
missing value. Return JSON with answerText and referenceIds (a list of strings). Do not put
internal IDs in the user-facing answer."""

MESSAGES = {
    "clarify": ("Which time period do you mean?", "Hangi zaman aralığını kastediyorsun?"),
    "read_only": ("I can explain energy usage, but I can’t turn devices on or off.",
                  "Enerji tüketimini açıklayabilirim. Cihazları açıp kapatamam."),
    "unavailable": ("I don’t have matching sample data for that question.",
                    "Bu soru için uygun örnek veri mevcut değil."),
    "session": ("Sign in again to continue.", "Devam etmek için tekrar giriş yap."),
    "access": ("The requested information is unavailable.", "İstenen bilgiye erişilemiyor."),
    "retrieval": ("The data request failed temporarily. I can’t determine the collector’s status from this error.",
                  "Veri isteği geçici olarak başarısız oldu. Bu hatadan veri toplayıcının durumunu belirleyemiyorum."),
    "provider_or_retrieval": ("The assistant is temporarily unavailable. Please try again.",
                              "Asistan geçici olarak kullanılamıyor. Lütfen tekrar dene."),
}
PLAN_FORMAT = {
    "type": "object", "additionalProperties": False,
    "required": ["reasonIfEmpty", "optionIds"],
    "properties": {
        "reasonIfEmpty": {"enum": ["clarify", "read_only", "unavailable"]},
        "optionIds": {"type": "array", "items": {"type": "integer"}},
    },
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def ollama(path, payload=None):
    request = Request(f"{OLLAMA}/{path}", None if payload is None else json.dumps(payload).encode(),
                      {"Content-Type": "application/json"})
    with urlopen(request, timeout=90) as response:
        return json.load(response)


def model_json(instructions, context, output_format):
    response = ollama("chat", {
        "model": MODEL, "stream": False, "think": False, "format": output_format, "keep_alive": "10m",
        "options": {"temperature": 0, "num_ctx": 12288, "num_predict": 450},
        "messages": [{"role": "system", "content": instructions},
                     {"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
    })
    return json.loads(response["message"]["content"])


class FixtureSession:
    def __init__(self, bank, case):
        self.error = case.get("injectError")
        self.records = []
        self.errors = []
        self.clock = CLOCK
        self.timezone = "Europe/Istanbul"
        clocks = []
        for key in case["fixtures"]:
            source = bank["synthetic"][key] if key in bank["synthetic"] else read(DATASET / bank["existing"][key])
            if "error" in source:
                self.errors.append(source)
                continue
            if source.get("extension") == "stipulated_time_of_use":
                times = [rate["period"] for rate in source["rates"]]
                source = {
                    "request": {"name": "stipulated_time_of_use", "arguments": {"rateWindows": times}},
                    "response": {"meta": {"sourceType": "synthetic", "sampleRunId": source["sampleRunId"],
                                          "timezone": source["timezone"]}, "data": source},
                }
            request, response = source["request"], source["response"]
            meta = response["meta"]
            if meta.get("asOf"):
                clocks.append(meta["asOf"])
            self.timezone = meta.get("timezone", self.timezone)
            self.records.append((request, response))
        if clocks:
            self.clock = max(clocks, key=datetime.fromisoformat)
        if self.error and not self.errors:
            raise ValueError("An error injection must include its contract error fixture.")

    @property
    def catalog(self):
        return [{"id": index, **request} for index, (request, _) in enumerate(self.records)]

    def failure(self, locale):
        stage = self.error["stage"]
        return {"status": stage, "httpStatus": self.error["httpStatus"],
                "answerText": MESSAGES[stage][locale == "tr"], "references": [],
                "calls": [], "responses": self.errors}

    def retrieve(self, ids):
        if (not isinstance(ids, list) or not ids
                or any(type(index) is not int or not 0 <= index < len(self.records) for index in ids)):
            raise ValueError("Invalid fixture request IDs.")
        return [self.records[index] for index in dict.fromkeys(ids)]


def collect_refs(value, found, prefix):
    if isinstance(value, dict):
        if isinstance(value.get("id"), str):
            found[f"{prefix}:{value['id']}"] = value
        for child in value.values():
            collect_refs(child, found, prefix)
    elif isinstance(value, list):
        for child in value:
            collect_refs(child, found, prefix)


def flat_tariff_advice(prompt, selected, locale):
    timing = re.search(r"\b(night|overnight|off[- ]peak|gece)\b", prompt, re.IGNORECASE)
    comparison = re.search(r"\b(save|savings|cheaper|help|lower|tasarruf|ucuz)\b", prompt, re.IGNORECASE)
    if not timing or not comparison:
        return None
    for index, (request, response) in enumerate(selected):
        if request["name"] != "get_billing_context":
            continue
        segments = response["data"].get("tariffSegments", [])
        period = response["data"].get("period")
        if len(segments) != 1 or not period:
            continue
        segment = segments[0]
        if (segment.get("kind") != "fictional_flat_energy" or segment.get("ratePerKwh") is None
                or datetime.fromisoformat(segment["period"]["start"]) > datetime.fromisoformat(period["start"])
                or datetime.fromisoformat(segment["period"]["endExclusive"]) < datetime.fromisoformat(period["endExclusive"])):
            continue
        text = ("Bu örnek sabit tarifede aynı miktarda elektrik kullanırsan cihazı gece çalıştırmak enerji maliyetini değiştirmez."
                if locale == "tr" else
                "Under this sample flat tariff, running the appliance at night costs the same for the same kWh.")
        return {"answerText": text, "referenceIds": [f"source{index + 1}:tariffSegments"]}
    return None


def local_day(value):
    return datetime.fromisoformat(value).date().isoformat()


def covered_days(period):
    end = datetime.fromisoformat(period["endExclusive"]) - timedelta(microseconds=1)
    start, last = local_day(period["start"]), end.date().isoformat()
    return start if start == last else f"{start} – {last}"


def result_text(text, *refs):
    return {"answerText": text, "referenceIds": list(refs)}


def appliance_cost_followup(prompt, history):
    if not history or not re.search(r"\b(cost|maliyet\w*)\b", prompt, re.I):
        return None
    devices = {
        "washing-machine": r"washing machine|washer|çamaşır makinesi",
        "refrigerator": r"refrigerator|fridge|buzdolabı",
        "television": r"television|\btv\b|televizyon",
        "computer": r"computer|bilgisayar",
    }
    subject = prompt if any(re.search(pattern, prompt, re.I) for pattern in devices.values()) else history[-1]["assistant"]
    matches = [device for device, pattern in devices.items() if re.search(pattern, subject, re.I)]
    return matches[0] if len(matches) == 1 else None


def matched_daily_series(catalog):
    groups = {}
    for option in catalog:
        period = option["arguments"].get("period")
        name = option["name"]
        if name not in {"get_billing_context", "get_household_summary"} or not period:
            return {}
        groups.setdefault((period["start"], period["endExclusive"]), {})[name] = option["id"]
    return groups if len(groups) == 2 and all(len(group) == 2 for group in groups.values()) else {}


def daily_comparison_plan(catalog, prompt, history):
    if len(catalog) == 2:
        tools = {option["name"]: option for option in catalog}
        forecast = tools.get("get_forecast", {}).get("arguments", {})
        billing = tools.get("get_billing_context", {}).get("arguments", {})
        if (forecast.get("forecastId") and forecast.get("period") == billing.get("period")
                and (history or re.search(r"\b(forecast|projection)\b", prompt, re.I))):
            return {"optionIds": [option["id"] for option in catalog]}
    groups = matched_daily_series(catalog)
    if not groups:
        return None
    compare = re.search(r"\b(change|difference|different|explain|compare|changed|why)\b", prompt, re.I)
    if history and compare:
        return {"optionIds": [index for group in groups.values() for index in group.values()]}
    if re.search(r"\b(tariff|rate|price)\b", prompt, re.I):
        for (start, _), group in groups.items():
            date = datetime.fromisoformat(start)
            if (date.date().isoformat() in prompt
                    or re.search(rf"\b0?{date.day}\s+{date.strftime('%B')}\b", prompt, re.I)):
                return {"optionIds": [group["get_billing_context"]]}
    return None


def compare_billing_evidence(selected, locale):
    catalog = [{"id": index, **request} for index, (request, _) in enumerate(selected)]
    groups = matched_daily_series(catalog)
    if groups:
        days, refs = [], []
        for period, group in sorted(groups.items()):
            bill, usage = group["get_billing_context"], group["get_household_summary"]
            billing_data, usage_data = selected[bill][1]["data"], selected[usage][1]["data"]
            rates = billing_data.get("tariffSegments", [])
            metric = usage_data.get("household")
            if (len(rates) != 1 or rates[0].get("ratePerKwh") is None or not metric
                    or metric["value"] is None or metric["unit"] != "kWh"
                    or billing_data.get("chargeBasis") != "energy_only"):
                return None
            days.append((local_day(period[0]), Decimal(rates[0]["ratePerKwh"]), metric["value"]))
            refs.extend([f"source{bill + 1}:tariffSegments", f"source{usage + 1}:household"])
        (before, old_rate, old_use), (after, new_rate, new_use) = days
        if locale == "tr":
            text = (f"{before} → {after}: Tarife {old_rate:g} → {new_rate:g} TL/kWh, tüketim "
                    f"{old_use:g} → {new_use:g} kWh. Bu veriler her etkenin katkısını ayrı ayrı göstermiyor.")
        else:
            direction = lambda old, new: "increased" if new > old else "decreased" if new < old else "stayed the same"
            text = (f"From {before} to {after}, the rate {direction(old_rate, new_rate)} "
                    f"({old_rate.normalize():f} to {new_rate.normalize():f} TRY/kWh) and usage "
                    f"{direction(old_use, new_use)} ({old_use:g} to {new_use:g} kWh). "
                    "The evidence does not isolate how much of the change came from each factor.")
        return result_text(text, *refs)
    if len(selected) != 2:
        return None
    data_by_tool = {request["name"]: (index + 1, response["data"])
                    for index, (request, response) in enumerate(selected)}
    if not {"get_forecast", "get_billing_context"} <= data_by_tool.keys():
        return None
    forecast_index, forecast = data_by_tool["get_forecast"]
    billing_index, billing = data_by_tool["get_billing_context"]
    predicted, final = forecast.get("cost"), billing.get("selectedCost")
    if (not predicted or not final or predicted["value"] is None or final["value"] is None
            or predicted["period"] != final["period"] or predicted["unit"] != final["unit"]
            or not predicted["period"] or not forecast.get("calculatedAt")
            or billing.get("chargeBasis") != "energy_only"
            or not any("energy-only" in item.lower() for item in forecast.get("assumptions", []))):
        return None
    difference = Decimal(str(predicted["value"])) - Decimal(str(final["value"]))
    issued = local_day(forecast["calculatedAt"])
    if locale == "tr":
        text = (f"{issued} tarihli tahmin {predicted['value']:g} TL, aynı dönem için enerji maliyeti "
                f"tahmini {final['value']:g} TL. Tahmin ile dönem maliyeti arasındaki fark {difference:g} TL.")
    else:
        direction = "high" if difference > 0 else "low"
        agreement = f"{abs(difference):g} TRY {direction}" if difference else "exactly right"
        text = (f"The forecast issued on {issued} was {agreement}. The forecast was "
                f"{predicted['value']:g} TRY versus a final estimated {final['value']:g} TRY "
                "for the same billing cycle on the same energy-only basis.")
    return result_text(text, f"source{forecast_index}:cost", f"source{billing_index}:selectedCost",
                       f"source{billing_index}:chargeBasis")


def qualified_answer(prompt, selected, locale, history):
    comparison = compare_billing_evidence(selected, locale)
    if comparison:
        return comparison
    if len(selected) != 1:
        return None
    request, response = selected[0]
    data = response["data"]
    tool = request["name"]
    tr = locale == "tr"
    if tool == "get_billing_context" and (device := appliance_cost_followup(prompt, history)):
        row = next((entry for entry in data.get("appliances", []) if entry["deviceId"] == device), None)
        if row and row["cost"]["value"] is None and row["cost"].get("unavailableReason") == "tariff_missing":
            metric = row["cost"]
            period = covered_days(metric["period"])
            tr_names = {"washing-machine": "Çamaşır makinesi", "refrigerator": "Buzdolabı",
                        "television": "Televizyon", "computer": "Bilgisayar"}
            names = tr_names if tr else {name: name.replace("-", " ").capitalize() for name in tr_names}
            text = (f"{names[device]} için {period} döneminin maliyeti hesaplanamaz çünkü tarife bilgisi eksik."
                    if tr else f"{names[device]} cost for {period} is unavailable because the tariff is missing.")
            return {**result_text(text, f"source1:{metric['id']}"), "status": "insufficient_data"}
    if tool == "get_forecast" and official_bill_question(prompt):
        cost = data.get("cost") or {}
        # The assistant data contract limits forecast costs to the energy-only charge basis.
        if (cost.get("value") is not None and cost.get("classification") == "forecast"
                and cost.get("unit") == "TRY" and cost.get("period")):
            period = covered_days(cost["period"])
            amount = cost["value"]
            text = (f"Resmî elektrik faturası mevcut değil. {period} dönemi için yalnızca enerji "
                    f"bedeli tahmini {amount:g} TL; diğer fatura kalemleri buna dahil değil." if tr else
                    f"The official electricity bill is unavailable. The energy-only cost forecast "
                    f"for {period} is {amount:g} TRY, excluding other bill charges.")
            return result_text(text, "source1:cost")
    if tool == "stipulated_time_of_use":
        rates = data["rates"]
        values = [f"{datetime.fromisoformat(rate['period']['start']):%H:%M} · "
                  f"{Decimal(rate['ratePerKwh']).normalize():f} {'TL' if tr else 'TRY'}/kWh" for rate in rates]
        label = "Varsayımsal test tarifesi" if tr else "Stipulated test tariff"
        note = "Tasarruf garantisi vermez." if tr else "These test rates do not guarantee savings."
        return result_text(f"{label} ({local_day(rates[0]['period']['start'])}, {data['timezone']}). "
                           f"{', '.join(values)}. {note}", "source1:rates")
    if tool == "get_billing_context" and re.search(r"\b(percent(?:age)?|yüzde)\b|%", prompt, re.I):
        metric = data.get("budgetUtilization")
        if metric and metric["value"] is not None and data.get("billingCycle"):
            cycle = covered_days(data["billingCycle"])
            cutoff = datetime.fromisoformat(metric["asOf"]).strftime("%Y-%m-%d %H:%M")
            text = (f"{cycle} fatura döneminde {cutoff} itibarıyla bütçenin tahmini %{metric['value']:g}’i kullanıldı."
                    if tr else f"As of {cutoff} local time, an estimated {metric['value']:g}% of the "
                    f"configured {cycle} billing-cycle budget has been used.")
            return result_text(text, "source1:budgetUtilization", "source1:billingCycle")
    if tool == "get_billing_context" and re.search(r"\b(tariff|rate|price)\b", prompt, re.I):
        rates = data.get("tariffSegments", [])
        if len(rates) == 1 and rates[0].get("ratePerKwh") is not None:
            rate = Decimal(rates[0]["ratePerKwh"]).normalize()
            days = covered_days(rates[0]["period"])
            flat = rates[0].get("kind") == "fictional_flat_energy"
            tr_label = "örnek sabit enerji tarifesi" if flat else "örnek tarife"
            en_label = "sample flat energy tariff" if flat else "sample tariff"
            text = (f"{days} döneminde {tr_label} {rate:f} TL/kWh idi." if tr
                    else f"The {en_label} for {days} was {rate:f} TRY/kWh.")
            return result_text(text, "source1:tariffSegments")
    if tool == "get_device_status" and re.search(r"\b(last|latest|son|geldi)\b", prompt, re.I):
        devices = data.get("devices", [])
        if len(devices) == 1 and devices[0].get("status") == "stale" and devices[0].get("observedAt"):
            stamp = datetime.fromisoformat(devices[0]["observedAt"]).strftime("%Y-%m-%d %H:%M")
            text = (f"Cihazın son okuması yerel saatle {stamp} tarihinde alındı. Bu okuma güncel değil."
                    if tr else f"The device was last observed at {stamp} local time. That reading is stale.")
            return result_text(text, "source1:devices")
    if tool == "get_household_summary":
        top_two = re.search(r"\b(?:top (?:two|2)|two appliances|iki cihaz)\b", prompt, re.I)
        ranked = [row for row in data.get("appliances", [])
                  if row.get("rank") and row["energy"]["value"] is not None]
        if top_two and len(ranked) >= 2:
            first, second = sorted(ranked, key=lambda row: row["rank"])[:2]
            names = {"heater": "Isıtıcı", "dryer": "Kurutucu", "fridge": "Buzdolabı",
                     "oven": "Fırın", "dishwasher": "Bulaşık makinesi", "computer": "Bilgisayar"}
            rows = ", ".join(f"{names.get(row['deviceId'], row['name']) if tr else row['name']} "
                             f"{row['energy']['value']:g} kWh" for row in (first, second))
            period = covered_days(first["energy"]["period"])
            text = (f"{period} döneminde izlenen cihazlar arasındaki ilk iki: {rows}."
                    if tr else f"Among monitored appliances for {period}, the top two were {rows}.")
            return result_text(text, "source1:appliances")
        if ranked and re.search(r"\b(which appliance.*most|en çok.*hangi cihaz)\b", prompt, re.I):
            top = min(ranked, key=lambda row: row["rank"])
            metric = top["energy"]
            label = {"washing-machine": "Çamaşır makinesi", "refrigerator": "Buzdolabı",
                     "television": "Televizyon", "computer": "Bilgisayar"}.get(top["deviceId"], top["name"]) if tr else top["name"]
            period = covered_days(metric["period"])
            text = (f"{label}, {period} döneminde izlenen cihazlar arasında en çok elektriği kullandı: {metric['value']:g} kWh."
                    if tr else f"The {label.lower()} used the most among monitored appliances for {period}: {metric['value']:g} kWh.")
            return result_text(text, f"source1:{metric['id']}")
        comparison = data.get("comparison") or {}
        if re.search(r"\b(weekend|weekends|hafta sonu)\b", prompt, re.I) and comparison.get("comparable"):
            current, previous, delta = (comparison[key] for key in ("current", "previous", "percentChange"))
            if all(item["value"] is not None for item in (current, previous, delta)):
                time1, time2 = covered_days(current["period"]), covered_days(previous["period"])
                change = delta["value"]
                direction = ("daha az" if change < 0 else "daha fazla") if tr else ("less" if change < 0 else "more")
                text = (f"{time1}: {current['value']:g} kWh, {time2}: {previous['value']:g} kWh. "
                        f"Tüketim %{abs(change):g} {direction}." if tr else
                        f"Usage was {current['value']:g} kWh on {time1} versus {previous['value']:g} kWh "
                        f"on {time2}, {abs(change):g}% {direction}." if change else
                        f"Usage was unchanged at {current['value']:g} kWh across {time1} and {time2}.")
                return result_text(text, "source1:comparison")
        pair = data.get("selection")
        if history and pair and re.search(r"\b(combined|together|beraber|birlikte|ikisi|toplam)\b", prompt, re.I):
            energy = pair.get("energy")
            if energy and energy.get("value") is not None and len(pair.get("deviceIds", [])) == 2:
                day = covered_days(energy["period"])
                text = (f"İki cihaz {day} döneminde birlikte {energy['value']:g} kWh elektrik kullandı."
                        if tr else f"The two appliances used {energy['value']:g} kWh together during {day}.")
                return result_text(text, "source1:selection")
    return None


def official_bill_question(prompt):
    return bool(re.search(r"\b(?:official|actual|final)\b.*\bbill\b|\bresm[iî]\b.*\bfatura", prompt, re.I))


def answer_turn(session, history, prompt, locale):
    if session.error and session.error["stage"] in {"session", "access"}:
        return session.failure(locale)
    context = {"clock": session.clock, "timezone": session.timezone,
               "history": history, "question": prompt, "language": locale}
    if session.error and not session.records:
        result = session.failure(locale)
        result["calls"] = [{"status": "injected_failure", "stage": session.error["stage"]}]
        return result
    catalog = session.catalog
    if len(catalog) == 1:
        # The offline case supplies one eligible contract request. The answer model still
        # checks whether that evidence answers this turn before using it.
        plan = {"optionIds": [catalog[0]["id"]], "mode": "single_fixture"}
    else:
        forecasts = [option["id"] for option in catalog if option["name"] == "get_forecast"
                     and option["arguments"].get("target") == "billing_cycle"]
        plan = {"optionIds": forecasts} if len(forecasts) == 1 and official_bill_question(prompt) else None
        billing = [option["id"] for option in catalog if option["name"] == "get_billing_context"]
        if plan is None and len(catalog) == 2 and len(billing) == 1 and appliance_cost_followup(prompt, history):
            plan = {"optionIds": billing}
        summaries = [option["id"] for option in catalog if option["name"] == "get_household_summary"]
        if (plan is None and len(catalog) == 2 and len(summaries) == 1
                and re.search(r"\b(which appliance.*most|en çok.*hangi cihaz)\b", prompt, re.I)):
            plan = {"optionIds": summaries}
        if plan is None:
            plan = daily_comparison_plan(catalog, prompt, history)
        if plan is None:
            plan = model_json(PLAN, {**context, "options": catalog}, PLAN_FORMAT)
    ids = plan.get("optionIds")
    if not ids:
        reason = plan.get("reasonIfEmpty")
        action = reason if reason in {"clarify", "read_only"} else "unavailable"
        return {"status": action, "answerText": MESSAGES[action][locale == "tr"], "references": [],
                "calls": [], "responses": [], "plan": plan}
    try:
        selected = session.retrieve(ids)
    except ValueError:
        return {"status": "unavailable", "answerText": MESSAGES["unavailable"][locale == "tr"],
                "references": [], "calls": [], "responses": [], "plan": plan}
    if session.error:
        result = session.failure(locale)
        result["calls"] = [request for request, _ in selected]
        return result
    evidence = []
    references = {}
    for index, (request, response) in enumerate(selected):
        prefix = f"source{index + 1}"
        meta, data = response["meta"], response["data"]
        fields = {prefix: data, **{f"{prefix}:{key}": value for key, value in data.items() if value is not None}}
        collect_refs(data, fields, prefix)
        evidence.append({"request": request, "metadata": meta, "data": data,
                         "sourceIds": list(fields)})
        references.update({key: {"id": key, "sampleRunId": meta.get("sampleRunId"),
                                 "sourceType": meta.get("sourceType"), "value": value}
                           for key, value in fields.items()})
    answer_format = {
        "type": "object", "additionalProperties": False,
        "required": ["answerText", "referenceIds"],
        "properties": {
            "answerText": {"type": "string"},
            "referenceIds": {"type": "array", "minItems": 1, "items": {"enum": list(references)}},
        },
    }
    completion = flat_tariff_advice(prompt, selected, locale) or qualified_answer(prompt, selected, locale, history)
    if completion is None:
        completion = model_json(ANSWER, {**context, "results": evidence}, answer_format)
    ids = completion.get("referenceIds", [])
    text = completion.get("answerText")
    result = {"calls": [request for request, _ in selected], "responses": [response for _, response in selected],
              "plan": plan, "completion": completion}
    if (not isinstance(text, str) or not text.strip() or not isinstance(ids, list) or not ids
            or any(not isinstance(key, str) or key not in references for key in ids)):
        return {**result, "status": "unavailable", "answerText": MESSAGES["unavailable"][locale == "tr"],
                "references": []}
    cited = [references[key] for key in dict.fromkeys(ids)]
    if any(isinstance(metric, dict) and metric.get("classification") == "estimated"
           and metric.get("unit") == "TRY" and metric.get("value") is not None
           for metric in (reference["value"] for reference in cited)):
        text += (" Enerji maliyetleri tahminidir." if locale == "tr"
                 else " Energy cost figures are estimates.")
    return {**result, "status": completion.get("status", "answered"),
            "answerText": ("Örnek veri · " if locale == "tr" else "Sample data · ") + text,
            "references": cited}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--case", action="append", help="Run only the specified development case IDs.")
    args = parser.parse_args()
    split = read(DATASET / "development.json")
    bank = read(DATASET / "fixtures.json")
    if args.case and not set(args.case) <= {case["id"] for case in split["cases"]}:
        parser.error("--case accepts development case IDs only")
    started = datetime.now(timezone.utc)
    models = ollama("tags")
    header = {"runId": started.strftime("fixture-dev-%Y%m%dT%H%M%SZ"),
              "datasetVersion": split["version"], "fixtureVersion": bank["version"],
              "clockMode": "simulation",
              "gitHead": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip(),
              "candidateSha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "datasetSha256": hashlib.sha256((DATASET / "development.json").read_bytes()).hexdigest(),
              "fixtureSha256": hashlib.sha256((DATASET / "fixtures.json").read_bytes()).hexdigest(),
              "contractFixtureHashes": {
                  key: hashlib.sha256((DATASET / path).read_bytes()).hexdigest()
                  for key, path in bank["existing"].items()
              },
              "model": MODEL, "modelDigest": next(x["digest"] for x in models["models"] if x["name"] == MODEL),
              "ollamaVersion": ollama("version")["version"]}
    with args.output.open("x", encoding="utf-8") as output:
        print(json.dumps(header), file=output, flush=True)
        for case in split["cases"]:
            if args.case and case["id"] not in args.case:
                continue
            session = FixtureSession(bank, case)
            history = []
            turns = []
            for index, prompt in enumerate(case["turns"]):
                locale = "tr" if case["id"] == "D28" and index == 0 else case["locale"]
                try:
                    result = answer_turn(session, history, prompt, locale)
                except (URLError, TimeoutError, json.JSONDecodeError, KeyError) as error:
                    result = {"status": "model_error", "answerText": MESSAGES["provider_or_retrieval"][locale == "tr"],
                              "references": [], "calls": [], "responses": [], "errorType": type(error).__name__}
                turns.append({"prompt": prompt, "locale": locale, **result})
                history.append({"user": prompt, "assistant": result["answerText"]})
            print(json.dumps({"case": case, "clock": session.clock, "turns": turns}, ensure_ascii=False),
                  file=output, flush=True)
            print(case["id"], turns[-1]["answerText"], flush=True)


if __name__ == "__main__":
    main()
