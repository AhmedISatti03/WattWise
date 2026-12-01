"""Schema/example conformance evidence for #30; not ingestion implementation tests."""
from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal
import json
import re
from zoneinfo import ZoneInfo

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from wattwise.config import REPO_ROOT

API = REPO_ROOT / "docs/api"
INGESTION = API / "examples/v0.1/ingestion"
FORMATS = FormatChecker()


@FORMATS.checks("date-time", raises=(ValueError, TypeError))
def offset_datetime(value):
    # jsonschema's optional RFC3339 dependency is absent in the pinned environment.
    # Validate actual calendar values as well as requiring an explicit UTC offset.
    if not isinstance(value, str):
        return True
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})", value):
        return False
    return datetime.fromisoformat(value.replace("t", "T").replace("z", "Z")).tzinfo is not None


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validator(filename, definition=None):
    schema = load(API / filename)
    Draft202012Validator.check_schema(schema)
    if definition:
        schema = {"$schema": schema["$schema"], "$defs": schema["$defs"], "$ref": f"#/$defs/{definition}"}
    return Draft202012Validator(schema, format_checker=FORMATS)


def valid_event():
    return deepcopy(load(INGESTION / "01-success.json")["request"]["events"][0])


def test_seven_ingestion_examples_keep_expected_results_and_state():
    envelope = validator("ingestion-batch.schema.json", "batchEnvelope")
    event_schema = validator("ingestion-batch.schema.json", "readingEvent")
    response_schema = validator("ingestion-batch.schema.json", "batchResponse")
    stored = {}
    observations = {}
    scenarios = sorted(INGESTION.glob("[0-9]*.json"))
    assert len(scenarios) == 7
    for path in scenarios:
        example = load(path)
        assert example["sample"] is True
        assert example["expectedHttpStatus"] == 200
        envelope.validate(example["request"])
        response_schema.validate(example["response"])
        events = example["request"]["events"]
        outcomes = example["response"]["results"]
        clock = datetime.fromisoformat("2026-10-28T14:01:00Z" if path.name.startswith("07-") else "2026-10-28T13:00:00Z")
        assert len(outcomes) == len(events)
        for index, (event, outcome) in enumerate(zip(events, outcomes, strict=True)):
            assert datetime.fromisoformat(event["collected_at"]) <= clock + timedelta(seconds=120)
            assert outcome["eventIndex"] == index
            assert outcome["eventId"] == event["event_id"]
            key = (event["collector_id"], event["event_id"])
            if outcome["status"] == "accepted":
                event_schema.validate(event)
                assert key not in stored
                observed = event["device_measured_at"] if event["timestamp_basis"] == "device_measurement" else event["collected_at"]
                observation_key = (event["device_id"], event["sample_run_id"], observed)
                assert observation_key not in observations
                observations[observation_key] = key
                stored[key] = (deepcopy(event), outcome["receivedAt"])
            elif outcome["status"] == "already_stored":
                assert stored[key] == (event, outcome["receivedAt"])
            elif outcome["code"] == "event_conflict":
                assert stored[key][0] != event
                assert stored[key][0]["energy_import_total_kwh"] == 102
            elif outcome["code"] == "invalid_reading_value":
                assert not event_schema.is_valid(event)
            else:
                pytest.fail(f"No conformance expectation for {outcome}")
    # Counts derive from accepted examples, not a running storage service.
    assert len(stored) == 8
    by_id = {event["event_id"]: event for event, _ in stored.values()}
    reset = by_id["48262d61-2b10-4b67-9a24-030581467005"]
    prior = by_id[reset["reset_evidence"]["previous_event_id"]]
    assert reset["counter_epoch"] == prior["counter_epoch"] + 1
    assert reset["device_id"] == prior["device_id"]
    assert reset["sample_run_id"] == prior["sample_run_id"]
    assert reset["collected_at"] > prior["collected_at"]
    assert reset["energy_import_total_kwh"] < prior["energy_import_total_kwh"]
    # Late 09:00Z counter splits 2 kWh into 1+1 without changing total.
    epoch_zero = sorted((e for e, _ in stored.values() if e["counter_epoch"] == 0), key=lambda e: e["collected_at"])
    counters = [Decimal(str(e["energy_import_total_kwh"])) for e in epoch_zero]
    assert counters == [Decimal(100), Decimal(101), Decimal(102), Decimal(103)]
    assert counters[2] - counters[0] == (counters[1] - counters[0]) + (counters[2] - counters[1]) == 2


@pytest.mark.parametrize("count,expected", [(0, False), (1, True), (100, True), (1000, True), (1001, False)])
def test_confirmed_batch_count_limits(count, expected):
    assert validator("ingestion-batch.schema.json", "batchEnvelope").is_valid({"schema_version": 1, "events": [valid_event()] * count}) is expected


def test_valid_envelope_deliberately_allows_invalid_event_for_individual_rejection():
    envelope = {"schema_version": 1, "events": [valid_event(), None, "invalid event"]}
    validator("ingestion-batch.schema.json", "batchEnvelope").validate(envelope)
    assert not validator("ingestion-batch.schema.json", "readingEvent").is_valid(None)


@pytest.mark.parametrize("field", ["power_w", "energy_import_total_kwh"])
def test_single_supported_measurement_requires_partial_flag(field):
    event = valid_event()
    event[field] = None
    event["quality_flags"] = ["partial_measurement"]
    check = validator("ingestion-batch.schema.json", "readingEvent")
    check.validate(event)
    event["quality_flags"] = []
    assert not check.is_valid(event)


@pytest.mark.parametrize("change", [
    {"power_w": None, "energy_import_total_kwh": None, "quality_flags": ["partial_measurement"]},
    {"power_w": -1}, {"energy_import_total_kwh": -1},
    {"energy_export_total_kwh": 1}, {"power_w": "820"},
    {"event_id": "not-a-uuid"}, {"counter_epoch": -1},
    {"collected_at": "2026-10-28T08:00:00"},
    {"collected_at": "2026-02-31T08:00:00Z"},
    {"sample_run_id": None}, {"source_kind": "physical_device"},
    {"timestamp_basis": "device_measurement", "device_measured_at": None},
])
def test_invalid_ingestion_event_shapes(change):
    event = valid_event()
    event.update(change)
    assert not validator("ingestion-batch.schema.json", "readingEvent").is_valid(event)


def test_reset_evidence_is_source_consistent_but_does_not_claim_hardware_corroboration():
    event = deepcopy(load(INGESTION / "05-verified-reset.json")["request"]["events"][0])
    check = validator("ingestion-batch.schema.json", "readingEvent")
    check.validate(event)
    event["reset_evidence"]["kind"] = "device_reset"
    assert not check.is_valid(event)
    event["source_kind"] = "physical_device"
    event["sample_run_id"] = None
    check.validate(event)  # Shape only; physical corroboration is still #4 work.
    event["reset_evidence"]["kind"] = "simulated_reset"
    assert not check.is_valid(event)


def test_rfc3339_lowercase_date_separator_and_utc_are_valid_transport():
    event = valid_event()
    event["collected_at"] = "2026-10-28t08:00:00z"
    validator("ingestion-batch.schema.json", "readingEvent").validate(event)


@pytest.mark.parametrize("number", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_measurements_cannot_be_standard_json(number):
    event = valid_event()
    event["power_w"] = number
    with pytest.raises(ValueError):
        json.dumps(event, allow_nan=False)


@pytest.mark.parametrize("filename,definition", [
    ("household-create-complete.json", "HouseholdCreate"),
    ("household-create-partial.json", "HouseholdCreate"),
    ("household-patch-clear.json", "HouseholdPatch"),
    ("household-response-complete.json", "HouseholdResponse"),
    ("household-response-partial.json", "HouseholdResponse"),
])
def test_settings_transport_examples_match_confirmed_shape(filename, definition):
    data = load(API / "examples/v0.1/settings" / filename)
    validator("account-settings.schema.json", definition).validate(data)
    if "timezone" in data:
        zone = ZoneInfo(data["timezone"])
        if data.get("billingCycle"):
            start = datetime.fromisoformat(data["billingCycle"]["start"])
            end = datetime.fromisoformat(data["billingCycle"]["endExclusive"])
            assert start < end
            assert start.astimezone(zone).time().isoformat() == "00:00:00"
            assert end.astimezone(zone).time().isoformat() == "00:00:00"
    if data.get("budget"):
        assert Decimal(data["budget"]["value"]) > 0
    if data.get("tariff"):
        assert Decimal(data["tariff"]["ratePerKwh"]) * 12 == Decimal("36.00")


@pytest.mark.parametrize("change", [
    {"name": "  "}, {"timezone": ""},
    {"budget": {"value": 800, "unit": "TRY", "chargeBasis": "energy_only"}},
    {"budget": {"value": "0.00", "unit": "TRY", "chargeBasis": "energy_only"}},
    {"budget": {"value": "800.0", "unit": "TRY", "chargeBasis": "energy_only"}},
    {"billingCycle": {"start": "2026-10-18T00:00:00+03:00"}},
])
def test_invalid_settings_transport(change):
    data = load(API / "examples/v0.1/settings/household-create-complete.json")
    data.update(change)
    assert not validator("account-settings.schema.json", "HouseholdCreate").is_valid(data)


def test_patch_omission_and_null_are_distinct_transport_operations():
    check = validator("account-settings.schema.json", "HouseholdPatch")
    check.validate({"revision": 2, "name": "Renamed"})
    check.validate({"revision": 2, "budget": None})
    assert not check.is_valid({"budget": None})
    assert not check.is_valid({"revision": 0, "budget": None})
    assert not check.is_valid({"revision": 2, "budget": {"value": "800.00"}})


@pytest.mark.parametrize("filename,definition", [
    ("account-register.json", "AccountRegistration"),
    ("account-register-response.json", "AccountRegistrationResponse"),
    ("session-sign-in.json", "SignInRequest"),
    ("session-response.json", "SessionResponse"),
])
def test_account_session_body_examples(filename, definition):
    validator("account-settings.schema.json", definition).validate(load(API / "examples/v0.1/settings" / filename))


@pytest.mark.parametrize("password,valid", [("x" * 14, False), ("x" * 15, True), ("x" * 128, True), ("x" * 129, False), (" " * 15, True), ("ç🌱" * 8, True)])
def test_registration_password_length_without_trimming_or_composition_rules(password, valid):
    data = {"email": "sample@example.invalid", "password": password}
    assert validator("account-settings.schema.json", "AccountRegistration").is_valid(data) is valid


def test_session_http_example_matches_confirmed_24h_cookie_csrf_rules():
    folder = API / "examples/v0.1/settings"
    context = load(folder / "session-http-example.json")
    response = load(folder / context["responseBodyFile"])
    assert context["sample"] is True
    assert datetime.fromisoformat(response["expiresAt"]) - datetime.fromisoformat(context["issuedAt"]) == timedelta(hours=24)
    cookie = context["headers"]["Set-Cookie"]
    assert cookie.startswith("wattwise_session=")
    assert "Domain=" not in cookie
    for attribute in ("Path=/api/v1", "Max-Age=86400", "HttpOnly", "SameSite=Lax", "Secure"):
        assert attribute in cookie
    assert context["headers"]["Cache-Control"] == "no-store"
    assert context["mutationHeaders"]["X-CSRF-Token"] == response["csrfToken"]
    assert context["mutationHeaders"]["Origin"] == context["requestOrigin"]
    assert context["logoutSetCookie"].startswith("wattwise_session=;")
    assert "Path=/api/v1" in context["logoutSetCookie"] and "Max-Age=0" in context["logoutSetCookie"]
    assert context["expectedUnauthenticatedStatus"] == 401
    assert context["expectedInvalidCsrfStatus"] == 403
