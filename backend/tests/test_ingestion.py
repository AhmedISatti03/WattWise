from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
import simplejson as json
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import event as db_event
from sqlalchemy.exc import OperationalError

from wattwise.config import REPO_ROOT
from wattwise.main import create_app

ORIGIN = {"Origin": "https://ui.example"}
BASE = "https://api.example"
API = "/api/v1"
BATCH = f"{API}/collector/readings/batch"
EXAMPLES = REPO_ROOT / "docs/api/examples/v0.1/ingestion"
SCHEMA = json.loads((REPO_ROOT / "docs/api/ingestion-batch.schema.json").read_text(encoding="utf-8"))
RUN = "seed-42-ingestion"
START = "2026-10-28T08:00:00Z"
END = "2026-10-28T10:00:00Z"


@pytest.fixture
def settings_for_ingestion(migrated):
    return migrated.model_copy(update={"cors_origins": [ORIGIN["Origin"]]})


@pytest.fixture
def client(settings_for_ingestion):
    with TestClient(create_app(settings_for_ingestion), base_url=BASE) as instance:
        yield instance


def owner(client, email="ingestion-owner@example.com"):
    user = {"email": email, "password": "A long synthetic password"}
    assert client.post(f"{API}/accounts", json=user, headers=ORIGIN).status_code == 201
    signed_in = client.post(f"{API}/sessions", json=user, headers=ORIGIN)
    assert signed_in.status_code == 200
    headers = {**ORIGIN, "X-CSRF-Token": signed_in.json()["csrfToken"]}
    created = client.post(f"{API}/households", headers=headers, json={"name": "Test home", "timezone": "Europe/Istanbul"})
    assert created.status_code == 201
    return f"{API}/households/{created.json()['householdId']}", headers


def create(client, path, headers, body, key=None):
    response = client.post(path, json=body, headers={**headers, "Idempotency-Key": key or str(uuid4())})
    assert response.status_code == 201, response.text
    return response.json()


def provision(client, household, headers, source="synthetic", scheduled=True):
    collector = create(client, f"{household}/collectors", headers, {"name": "My collector", "sourceType": source})
    device = create(client, f"{household}/devices", headers,
                    {"name": "Monitor", "sourceType": source, "scope": "household", "collectorId": collector["collectorId"]})
    if source == "synthetic":
        resets = [{"deviceId": device["deviceId"], "observedAt": "2026-10-28T12:00:00Z"}] if scheduled else []
        create(client, f"{household}/ingestion-runs", headers,
               {"runId": RUN, "collectorId": collector["collectorId"], "clockAt": "2026-10-28T13:00:00Z", "resetSchedule": resets})
    return collector, device


def event_for(collector, device, at=START, **changes):
    source = collector["sourceType"]
    return {"event_id": str(uuid4()), "collector_id": collector["collectorId"], "device_id": device["deviceId"],
            "measurement_scope": device["scope"], "source_kind": "simulated" if source == "synthetic" else source,
            "sample_run_id": RUN if source == "synthetic" else None, "device_measured_at": None,
            "collected_at": at, "timestamp_basis": "collector_observation", "power_w": 100,
            "energy_import_total_kwh": 1, "counter_epoch": 0, "quality_flags": [], "reset_evidence": None, **changes}


def credential(collector):
    return {"Authorization": f"Bearer {collector['token']}"}


def submit(client, collector, *events):
    return client.post(BATCH, headers=credential(collector), json={"schema_version": 1, "events": list(events)})


def results(response):
    assert response.status_code == 200, response.text
    body = response.json()
    assert response.headers["x-request-id"] == body["meta"]["requestId"]
    validator = Draft202012Validator({"$defs": SCHEMA["$defs"], "$ref": "#/$defs/batchResponse"}, format_checker=FormatChecker())
    validator.validate(body)
    return body["results"]


def params(device, start=START, end="2026-10-28T15:00:00Z", **extra):
    return {"deviceId": device["deviceId"], "sampleRunId": RUN, "start": start, "endExclusive": end, **extra}


def test_documented_sequence_recalculates_and_survives_restart(client, settings_for_ingestion):
    household, headers = owner(client)
    collector, device = provision(client, household, headers)
    original_receipt = None
    first_receipts = {}
    for index, path in enumerate(sorted(EXAMPLES.glob("*.json")), start=1):
        fixture = json.loads(path.read_text(encoding="utf-8"))
        if index == 7:
            clock = client.patch(f"{household}/ingestion-runs/{RUN}/clock", headers=headers,
                                 json={"clockAt": "2026-10-28T14:01:00Z"})
            assert clock.status_code == 200
        payload = deepcopy(fixture["request"])
        for reading in payload["events"]:
            reading.update(collector_id=collector["collectorId"], device_id=device["deviceId"])
        actual = results(client.post(BATCH, headers=credential(collector), json=payload))
        for got, expected in zip(actual, fixture["response"]["results"], strict=True):
            assert {key: got[key] for key in ("eventIndex", "eventId", "status", "code")} == {
                key: expected[key] for key in ("eventIndex", "eventId", "status", "code")
            }
            if got["status"] == "accepted":
                first_receipts[got["eventId"]] = got["receivedAt"]
            if got["status"] == "already_stored":
                original_receipt = first_receipts[got["eventId"]]
                assert got["receivedAt"] == original_receipt
        if index in (1, 6):
            response = client.get(f"{household}/readings/coverage", params=params(device, end=END, resolution="hour"))
            assert response.status_code == 200, response.text
            coverage = response.json()
            assert coverage["total"]["value"] == 2 and coverage["total"]["coverage"]["status"] == "complete"
            assert [bucket["value"] for bucket in coverage["buckets"]] == ([None, None] if index == 1 else [1, 1])
        if index == 5:
            latest = client.get(f"{household}/devices", params={"sampleRunId": RUN}).json()["devices"][0]
            assert latest["lastReadingAt"] == "2026-10-28T13:00:00Z"
        if index == 6:
            after_late = client.get(f"{household}/devices", params={"sampleRunId": RUN}).json()["devices"][0]
            assert after_late["lastReadingAt"] == latest["lastReadingAt"]
            assert after_late["lastReceivedAt"] == latest["lastReceivedAt"]
    assert original_receipt is not None
    reset_coverage = client.get(f"{household}/readings/coverage", params=params(
        device, start="2026-10-28T11:00:00Z", end="2026-10-28T14:00:00Z", resolution="hour")).json()
    assert [x["value"] for x in reset_coverage["buckets"]] == [None, 0.5, 0.5]
    assert reset_coverage["total"]["value"] == 1 and reset_coverage["total"]["coverage"]["status"] == "partial"
    assert reset_coverage["total"]["coverage"]["gaps"] == [{"start": "2026-10-28T11:00:00Z", "endExclusive": "2026-10-28T12:00:00Z"}]
    cookie = client.cookies["wattwise_session"]
    client.app.state.engine.dispose()
    with TestClient(create_app(settings_for_ingestion), base_url=BASE) as restarted:
        restarted.cookies.set("wattwise_session", cookie)
        page = restarted.get(f"{household}/readings", params=params(device))
        assert page.status_code == 200, page.text
        assert len(page.json()["items"]) == len(first_receipts) == 8
        assert page.json()["nextCursor"] is None
        assert {item["eventId"]: item["receivedAt"] for item in page.json()["items"]} == first_receipts
        reset_row = next(item for item in page.json()["items"] if "counter_reset" in item["qualityFlags"])
        previous = next(item for item in page.json()["items"] if item["observedAt"] == "2026-10-28T11:00:00Z")
        assert reset_row["resetEvidence"] == {"kind": "simulated_reset", "previousEventId": previous["eventId"]}


def test_registration_ownership_idempotency_and_revocation(client, settings_for_ingestion):
    household, headers = owner(client)
    body = {"name": "Synthetic collector", "sourceType": "synthetic"}
    path = f"{household}/collectors"
    first = create(client, path, headers, body, "first-key")
    replay = create(client, path, headers, body, "first-key")
    assert replay["collectorId"] == first["collectorId"] and replay["token"] is None
    conflict = client.post(path, json={**body, "name": "Renamed"}, headers={**headers, "Idempotency-Key": "first-key"})
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "idempotency_conflict"
    listed = client.get(path).json()["items"]
    assert len(listed) == 1 and "token" not in listed[0] and first["token"] not in str(listed)
    assert client.post(path, json=body, headers=headers).status_code == 422
    with TestClient(create_app(settings_for_ingestion), base_url=BASE) as other:
        other_home, other_headers = owner(other, "foreign@example.com")
        assert other.get(path).status_code == 404
        assert other.get(f"{household}/devices").status_code == 404
        assert other.get(f"{household}/readings", params={"deviceId": "dummy", "start": START, "endExclusive": END}).status_code == 404
        device_body = {**body, "collectorId": first["collectorId"], "scope": "appliance"}
        assert other.post(f"{other_home}/devices", json=device_body,
                          headers={**other_headers, "Idempotency-Key": "foreign"}).status_code == 404
        assert other.delete(f"{household}/collectors/{first['collectorId']}/token", headers=other_headers).status_code == 404
    own_device = create(client, f"{household}/devices", headers,
                        {**body, "collectorId": first["collectorId"], "scope": "appliance"})
    unauthorized = event_for(first, own_device, device_id=str(uuid4()))
    assert results(submit(client, first, unauthorized))[0]["code"] == "device_unavailable"
    assert client.delete(f"{household}/collectors/{first['collectorId']}/token", headers=headers).status_code == 204
    assert submit(client, first, unauthorized).status_code == 401
    assert client.get(path).json()["items"][0]["credentialActive"] is False


def test_request_and_event_validation(client):
    household, headers = owner(client)
    collector, device = provision(client, household, headers)
    auth = credential(collector)
    assert client.post(BATCH, json={"schema_version": 1, "events": [None]}).status_code == 401
    assert client.post(BATCH, headers=auth, content=b"\xff").status_code == 400
    assert client.post(BATCH, headers=auth, content=b"{").status_code == 400
    assert client.post(BATCH, headers=auth, json={"schema_version": True, "events": [None]}).status_code == 422
    assert client.post(BATCH, headers=auth, json={"schema_version": 1, "events": []}).status_code == 422
    assert client.post(BATCH, headers=auth, json={"schema_version": 1, "events": [None] * 1001}).status_code == 422
    too_large = client.post(BATCH, headers=auth, content=iter([b" " * (1024 * 512), b" " * (1024 * 512), b" "]))
    assert too_large.status_code == 413 and "results" not in too_large.json()
    malformed = [None, {"event_id": "bad"}, event_for(collector, device, power_w="12"),
                 event_for(collector, device, power_w=True), event_for(collector, device, power_w=None, energy_import_total_kwh=None),
                 event_for(collector, device, energy_export_total_kwh=20),
                 event_for(collector, device, at="2026-10-28T08:00:00"),
                 event_for(collector, device, timestamp_basis="device_measurement"),
                 event_for(collector, device, power_w=None), event_for(collector, device, measurement_scope="appliance")]
    accepted = event_for(collector, device, power_w=0, energy_import_total_kwh=0)
    response = results(submit(client, collector, *malformed, accepted))
    assert [x["code"] for x in response] == ["invalid_event", "invalid_event", "invalid_reading_value", "invalid_reading_value",
                                           "invalid_reading_value", "unsupported_measurement", "invalid_observation_time",
                                           "invalid_observation_time", "invalid_event", "device_unavailable", None]
    assert response[0]["eventId"] is None and response[1]["eventId"] is None
    assert response[-1]["status"] == "accepted"
    beyond_float = event_for(collector, device)
    oversized_value = json.dumps({"schema_version": 1, "events": [beyond_float]}).replace('"power_w": 100', '"power_w": 1e600')
    response = results(client.post(BATCH, headers=auth, content=oversized_value))
    assert response[0]["code"] == "invalid_reading_value"


def test_clock_windows_retries_and_run_isolation(client):
    household, headers = owner(client)
    collector, device = provision(client, household, headers)
    earliest = event_for(collector, device, at="2026-09-01T12:00:00Z", energy_import_total_kwh=0)
    latest = event_for(collector, device, at="2026-10-28T13:02:00Z", energy_import_total_kwh=5)
    assert [item["status"] for item in results(submit(client, collector, earliest, latest))] == ["accepted", "accepted"]
    clock_path = f"{household}/ingestion-runs/{RUN}/clock"
    assert client.patch(clock_path, headers=headers, json={"clockAt": "2026-10-28T12:00:00Z"}).status_code == 409
    retry = dict(reversed(list(earliest.items())))
    too_late = event_for(collector, device, at="2026-09-28T13:01:59.999999Z", energy_import_total_kwh=2)
    within_late = event_for(collector, device, at="2026-09-28T13:02:00Z", energy_import_total_kwh=2)
    ahead = event_for(collector, device, at="2026-10-28T13:02:00.000001Z", energy_import_total_kwh=6)
    wrong = event_for(collector, device, at=latest["collected_at"], energy_import_total_kwh=5)
    batch = results(submit(client, collector, retry, too_late, within_late, ahead, wrong))
    assert [x["status"] for x in batch] == ["already_stored", "rejected", "accepted", "rejected", "rejected"]
    assert [x["code"] for x in batch] == [None, "outside_late_window", None, "invalid_observation_time", "observation_conflict"]
    create(client, f"{household}/ingestion-runs", headers,
           {"runId": "fresh-run", "collectorId": collector["collectorId"], "clockAt": "2026-10-28T13:00:00Z"})
    other = event_for(collector, device, at=latest["collected_at"], sample_run_id="fresh-run", energy_import_total_kwh=10)
    assert results(submit(client, collector, other))[0]["status"] == "accepted"
    isolated = client.get(f"{household}/readings", params=params(device, sampleRunId="fresh-run")).json()["items"]
    assert [item["eventId"] for item in isolated] == [other["event_id"]]


def test_resets_require_schedule_and_protect_neighbours(client):
    household, headers = owner(client)
    collector, device = provision(client, household, headers)
    baseline = event_for(collector, device, at="2026-10-28T10:00:00Z", energy_import_total_kwh=5)
    reset = event_for(collector, device, at="2026-10-28T12:00:00Z", energy_import_total_kwh=0, counter_epoch=1,
                      quality_flags=["counter_reset"], reset_evidence={"kind": "simulated_reset", "previous_event_id": baseline["event_id"]})
    unscheduled = {**reset, "collected_at": "2026-10-28T11:59:00Z"}
    wrong_previous = {**reset, "reset_evidence": {**reset["reset_evidence"], "previous_event_id": str(uuid4())}}
    below_prior = event_for(collector, device, at="2026-10-28T09:00:00Z", energy_import_total_kwh=6)
    late_before_reset = event_for(collector, device, at="2026-10-28T11:00:00Z", energy_import_total_kwh=6)
    batch = results(submit(client, collector, baseline, unscheduled, wrong_previous, reset, below_prior, late_before_reset))
    assert [x["code"] for x in batch] == [None, "reset_evidence_required", "reset_evidence_required", None,
                                          "reset_evidence_required", "reset_evidence_required"]
    assert batch[3]["status"] == "accepted"
    # A power-only observation cannot replace the preceding energy counter and leaves the transition intact.
    power = event_for(collector, device, at="2026-10-28T11:00:00Z", energy_import_total_kwh=None,
                      quality_flags=["partial_measurement"])
    assert results(submit(client, collector, power))[0]["status"] == "accepted"


def test_keyset_paging_and_known_zero(client):
    household, headers = owner(client)
    collector, device = provision(client, household, headers)
    rows = [event_for(collector, device, at=at, energy_import_total_kwh=0) for at in
            (START, "2026-10-28T09:00:00Z", END)]
    assert [r["status"] for r in results(submit(client, collector, *rows))] == ["accepted"] * 3
    path = f"{household}/readings"
    query = params(device, limit=1)
    first = client.get(path, params=query).json()
    assert first["items"][0]["eventId"] == rows[0]["event_id"]
    cursor = first["nextCursor"]
    assert client.get(path, params={**query, "start": "2026-10-28T07:00:00Z", "cursor": cursor}).status_code == 422
    altered = ('A' if cursor[0] != 'A' else 'B') + cursor[1:]
    assert client.get(path, params={**query, "cursor": altered}).status_code == 422
    second = client.get(path, params={**query, "cursor": cursor}).json()
    third = client.get(path, params={**query, "cursor": second["nextCursor"]}).json()
    assert [second["items"][0]["eventId"], third["items"][0]["eventId"]] == [row["event_id"] for row in rows[1:]]
    assert third["nextCursor"] is None
    assert len(client.get(path, params=params(device, end=END)).json()["items"]) == 2
    assert client.get(path, params=params(device, limit=1001)).status_code == 422
    assert client.get(path, params=params(device, end=START)).status_code == 422
    response = client.get(f"{path}/coverage", params=params(device, end=END, resolution="hour")).json()
    assert [bucket["value"] for bucket in response["buckets"]] == [0, 0]
    assert response["total"]["value"] == 0 and response["total"]["coverage"]["gaps"] == []
    assert client.get(f"{path}/coverage", params=params(device, end="2026-11-29T08:00:00Z", resolution="hour")).status_code == 422
    assert client.get(f"{path}/coverage", params=params(device, end="2027-11-01T08:00:00Z", resolution="day")).status_code == 422


def test_concurrent_delivery_and_failed_commit(client):
    household, headers = owner(client)
    collector, device = provision(client, household, headers)
    first = event_for(collector, device)

    def fail_once(conn):
        raise OperationalError("commit", {}, RuntimeError("synthetic storage failure"))

    engine = client.app.state.engine
    db_event.listen(engine, "commit", fail_once, once=True)
    failure = submit(client, collector, first)
    assert failure.status_code == 503 and failure.json()["error"]["retryable"] is True
    assert "results" not in failure.json() and "synthetic storage failure" not in failure.text
    with ThreadPoolExecutor(max_workers=2) as pool:
        concurrent = list(pool.map(lambda _: results(submit(client, collector, first))[0], range(2)))
    assert sorted(item["status"] for item in concurrent) == ["accepted", "already_stored"]
    assert concurrent[0]["receivedAt"] == concurrent[1]["receivedAt"]
    assert len(client.get(f"{household}/readings", params=params(device)).json()["items"]) == 1


def test_physical_readings_keep_observation_source_and_decimal_precision(client):
    household, headers = owner(client)
    collector, device = provision(client, household, headers, source="physical_device")
    now = datetime.now(UTC)
    start, end = now - timedelta(seconds=30), now - timedelta(seconds=20)
    original = event_for(collector, device, at=now.isoformat(), device_measured_at=start.isoformat(),
                         timestamp_basis="device_measurement", energy_import_total_kwh=Decimal("123456789.0123456789"))
    following = {**original, "event_id": str(uuid4()), "device_measured_at": end.isoformat(),
                 "energy_import_total_kwh": Decimal("123456789.0123456791")}
    reset = {**following, "event_id": str(uuid4()), "device_measured_at": (end + timedelta(seconds=1)).isoformat(),
             "counter_epoch": 1, "quality_flags": ["counter_reset"], "energy_import_total_kwh": 0,
             "reset_evidence": {"kind": "device_reset", "previous_event_id": following["event_id"]}}
    sent = client.post(BATCH, headers=credential(collector), content=json.dumps(
        {"schema_version": 1, "events": [original, following, reset]}, use_decimal=True))
    assert [item["code"] for item in results(sent)] == [None, None, "reset_evidence_required"]
    query = {"deviceId": device["deviceId"], "start": start.isoformat(), "endExclusive": end.isoformat()}
    reading = client.get(f"{household}/readings", params=query)
    item = json.loads(reading.content, use_decimal=True)["items"][0]
    assert item["sourceType"] == "physical_device" and item["sampleRunId"] is None
    assert item["timestampBasis"] == "device_measurement"
    assert item["collectedAt"] == now.isoformat() and item["deviceMeasuredAt"] == start.isoformat()
    assert item["energyImportTotalKwh"] == Decimal("123456789.0123456789")
    coverage = client.get(f"{household}/readings/coverage", params={**query, "resolution": "day"})
    assert json.loads(coverage.content, use_decimal=True)["total"]["value"] == Decimal("0.0000000002")
