import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import select, update

from wattwise import accounts as auth
from wattwise.config import REPO_ROOT
from wattwise.db import account_sessions, accounts
from wattwise.main import create_app

API = "/api/v1"
HTTPS_ORIGIN = "https://ui.example"
ORIGIN = {"Origin": HTTPS_ORIGIN}
USER = {"email": "alice@example.com", "password": "  İstanbul household 漢字  "}
SECOND_USER = {**USER, "email": "second@example.com"}
ACCOUNT_SCHEMA = json.loads((REPO_ROOT / "docs/api/account-settings.schema.json").read_text(encoding="utf-8"))
COMPLETE_SETTINGS = json.loads((REPO_ROOT / "docs/api/examples/v0.1/settings/household-create-complete.json")
                               .read_text(encoding="utf-8"))
PARTIAL_SETTINGS = {"name": "  Sample home  ", "timezone": "Europe/Istanbul"}


def validate_schema(response_json, schema_name):
    schema = {"$defs": ACCOUNT_SCHEMA["$defs"], "$ref": f"#/$defs/{schema_name}"}
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(response_json)


@pytest.fixture
def app_settings(migrated):
    return migrated.model_copy(update={"cors_origins": [HTTPS_ORIGIN, "http://localhost:5173"]})


@pytest.fixture
def client(app_settings):
    with TestClient(create_app(app_settings), base_url="https://api.example") as instance:
        yield instance


def register_and_sign_in(client, user=USER):
    registered = client.post(f"{API}/accounts", json=user, headers=ORIGIN)
    assert registered.status_code == 201, registered.text
    assert "set-cookie" not in registered.headers
    validate_schema(registered.json(), "AccountRegistrationResponse")
    assert registered.json()["householdId"] is None
    login = client.post(f"{API}/sessions", json=user, headers=ORIGIN)
    assert login.status_code == 200, login.text
    return login


def csrf_headers(session_body):
    return {**ORIGIN, "X-CSRF-Token": session_body["csrfToken"]}


def create_household(client, headers, settings=PARTIAL_SETTINGS):
    response = client.post(f"{API}/households", json=settings, headers=headers)
    assert response.status_code == 201, response.text
    validate_schema(response.json(), "HouseholdResponse")
    return response.json()


def test_account_password_and_session_storage(client):
    assert client.get(f"{API}/session").status_code == 401
    login = register_and_sign_in(client)
    validate_schema(login.json(), "SessionResponse")
    assert login.headers["cache-control"] == "no-store"
    cookie = login.headers["set-cookie"]
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie
    assert "Max-Age=86400" in cookie and "Path=/api/v1" in cookie and "Domain=" not in cookie
    with client.app.state.engine.connect() as conn:
        password_hash = conn.execute(select(accounts.c.password_hash)).scalar_one()
        stored = conn.execute(select(account_sessions)).mappings().one()
    assert password_hash.startswith("$argon2id$")
    assert auth.PASSWORD_HASHER.verify(password_hash, USER["password"])
    assert stored.token_hash == auth.token_hash(client.cookies[auth.COOKIE_NAME])
    restored = client.get(f"{API}/session")
    assert restored.status_code == 200
    assert restored.json() == login.json()
    assert restored.headers["cache-control"] == "no-store" and "set-cookie" not in restored.headers
    duplicate = client.post(f"{API}/accounts", json={**USER, "email": USER["email"].upper()}, headers=ORIGIN)
    assert duplicate.status_code == 409


def test_session_expiry_and_logout(client):
    signed_in = register_and_sign_in(client).json()
    headers = csrf_headers(signed_in)
    household = create_household(client, headers)
    assert client.get(f"{API}/session").json()["householdId"] == household["householdId"]
    cookie = client.cookies[auth.COOKIE_NAME]
    assert client.delete(f"{API}/session", headers=ORIGIN).json()["error"]["code"] == "csrf_invalid"
    logged_out = client.delete(f"{API}/session", headers=headers)
    assert logged_out.status_code == 204 and logged_out.content == b""
    assert "Max-Age=0" in logged_out.headers["set-cookie"] and "Path=/api/v1" in logged_out.headers["set-cookie"]
    assert logged_out.headers["cache-control"] == "no-store"
    assert client.get(f"{API}/session", headers={"Cookie": f"{auth.COOKIE_NAME}={cookie}"}).status_code == 401
    assert client.post(f"{API}/sessions", headers=ORIGIN, json=USER).json()["householdId"] == household["householdId"]
    with client.app.state.engine.begin() as conn:
        conn.execute(update(account_sessions).values(expires_at=0))
    expired = client.get(f"{API}/session")
    assert expired.status_code == 401 and expired.json()["error"]["code"] == "session_required"
    assert expired.headers["cache-control"] == "no-store"
    assert client.get(f"{API}/households/{household['householdId']}").status_code == 401


def test_origin_csrf_and_credentialed_cors(client):
    for path in ("accounts", "sessions"):
        missing = client.post(f"{API}/{path}", json=USER)
        assert missing.status_code == 403 and missing.json()["error"]["code"] == "origin_forbidden"
        wrong = client.post(f"{API}/{path}", json=USER, headers={"Origin": "https://ui.example.evil.test"})
        assert wrong.status_code == 403 and "access-control-allow-origin" not in wrong.headers
    preflight = client.options(f"{API}/households/example", headers={
        **ORIGIN, "Access-Control-Request-Method": "PATCH", "Access-Control-Request-Headers": "content-type,x-csrf-token",
    })
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == HTTPS_ORIGIN
    assert preflight.headers["access-control-allow-credentials"] == "true"
    login = register_and_sign_in(client)
    assert login.headers["access-control-allow-credentials"] == "true"
    for headers in (ORIGIN, {**ORIGIN, "X-CSRF-Token": "wrong"}):
        denied = client.post(f"{API}/households", json=PARTIAL_SETTINGS, headers=headers)
        assert denied.status_code == 403 and denied.json()["error"]["code"] == "csrf_invalid"
    assert client.get(f"{API}/session", headers=ORIGIN).json()["householdId"] is None


def test_loopback_http_must_be_enabled_and_hosts_must_match(app_settings):
    loopback = {"base_url": "http://localhost:8100", "client": ("127.0.0.1", 50000)}
    localhost_origin = {"Origin": "http://localhost:5173"}
    with TestClient(create_app(app_settings), **loopback) as client:
        response = client.post(f"{API}/accounts", json=USER, headers=localhost_origin)
        assert response.json()["error"]["code"] == "secure_transport_required"
    configured = app_settings.model_copy(update={"allow_insecure_loopback": True,
                                                 "cors_origins": ["http://localhost:5173", "http://127.0.0.1:5173"]})
    with TestClient(create_app(configured), **loopback) as client:
        mismatch = client.post(f"{API}/accounts", json=USER, headers={"Origin": "http://127.0.0.1:5173"})
        assert mismatch.status_code == 403 and mismatch.json()["error"]["code"] == "origin_forbidden"
        assert client.post(f"{API}/accounts", json=USER, headers=localhost_origin).status_code == 201
        login = client.post(f"{API}/sessions", json=USER, headers=localhost_origin)
        assert login.status_code == 200 and "Secure" not in login.headers["set-cookie"]
        assert client.get(f"{API}/session").status_code == 200


def test_credential_errors_and_throttling(client, monkeypatch):
    clock = 100
    monkeypatch.setattr(auth, "time", SimpleNamespace(time=auth.time.time, monotonic=lambda: clock))
    assert client.post(f"{API}/accounts", json=USER, headers=ORIGIN).status_code == 201
    wrong = {**USER, "password": USER["password"].strip()}
    first = client.post(f"{API}/sessions", json=wrong, headers=ORIGIN)
    second = client.post(f"{API}/sessions", json={**wrong, "email": SECOND_USER["email"]}, headers=ORIGIN)
    assert first.status_code == second.status_code == 401
    assert first.json()["error"] == second.json()["error"]
    for _ in range(auth.SIGN_IN_LIMIT - 2):
        assert client.post(f"{API}/sessions", json={**USER, "password": "wrong"}, headers=ORIGIN).status_code == 401
    limited = client.post(f"{API}/sessions", json=USER, headers=ORIGIN)
    assert limited.status_code == 429 and limited.headers["retry-after"] == str(auth.SIGN_IN_WINDOW)
    assert limited.json()["error"]["retryAfterSeconds"] == auth.SIGN_IN_WINDOW
    clock += auth.SIGN_IN_WINDOW
    assert client.post(f"{API}/sessions", json=USER, headers=ORIGIN).status_code == 200


def test_actionable_validation_keeps_saved_values(client):
    too_short = client.post(f"{API}/accounts", json={**USER, "password": "hidden"}, headers=ORIGIN)
    assert too_short.status_code == 422 and "hidden" not in too_short.text
    assert too_short.json()["error"]["fieldErrors"][0]["path"] == "password"
    invalid = client.post(f"{API}/accounts", content="{", headers={**ORIGIN, "Content-Type": "application/json"})
    assert invalid.status_code == 400
    headers = csrf_headers(register_and_sign_in(client).json())
    household = create_household(client, headers)
    path = f"{API}/households/{household['householdId']}"
    assert household["name"] == "Sample home"
    assert [item["field"] for item in household["setupCompleteness"]["missingFields"]] == ["billingCycle", "budget", "tariff"]
    cases = [
        ({"timezone": "Fake/Zone"}, "timezone", "invalid_timezone"),
        ({"name": "   "}, "name", "string_too_short"),
        ({"budget": {**COMPLETE_SETTINGS["budget"], "value": "0.00"}}, "budget.value", "must_be_positive"),
        ({"budget": {"value": "800.00"}}, "budget.unit", "missing"),
        ({"billingCycle": {**COMPLETE_SETTINGS["billingCycle"], "start": "2026-10-18T00:00:00Z"}},
         "billingCycle.start", "invalid_local_boundary"),
        ({"tariff": {**COMPLETE_SETTINGS["tariff"], "effectiveUntilExclusive": "2026-10-18T00:00:00+03:00"}},
         "tariff.effectiveUntilExclusive", "period_order"),
    ]
    for values, field, code in cases:
        failed = client.patch(path, json={"revision": 1, **values}, headers=headers)
        assert failed.status_code == 422, failed.text
        assert any(error["path"] == field and error["code"] == code for error in failed.json()["error"]["fieldErrors"])
    assert client.get(path).json() == household


def test_restart_ownership_and_null_versus_omitted_settings(client, app_settings):
    headers = csrf_headers(register_and_sign_in(client).json())
    partial = create_household(client, headers)
    path = f"{API}/households/{partial['householdId']}"
    assert client.post(f"{API}/households", json=PARTIAL_SETTINGS, headers=headers).status_code == 409
    saved = client.patch(path, json={"revision": 1, **COMPLETE_SETTINGS}, headers=headers)
    assert saved.status_code == 200, saved.text
    validate_schema(saved.json(), "HouseholdResponse")
    assert saved.json()["setupCompleteness"] == {"status": "complete", "missingFields": []}
    cleared = client.patch(path, json={"revision": 2, "budget": None}, headers=headers)
    assert cleared.status_code == 200 and cleared.json()["revision"] == 3
    assert cleared.json()["budget"] is None and cleared.json()["tariff"] == COMPLETE_SETTINGS["tariff"]
    assert cleared.json()["billingCycle"] == COMPLETE_SETTINGS["billingCycle"]
    cookie = client.cookies[auth.COOKIE_NAME]
    client.app.state.engine.dispose()
    with TestClient(create_app(app_settings), base_url="https://api.example") as second:
        second.cookies.set(auth.COOKIE_NAME, cookie)
        assert second.get(f"{API}/session").json()["householdId"] == partial["householdId"]
        assert second.get(path).json() == cleared.json()
        second.cookies.clear()
        other_headers = csrf_headers(register_and_sign_in(second, SECOND_USER).json())
        own = create_household(second, other_headers)
        assert second.get(f"{API}/households/{own['householdId']}").json() == own
        assert second.get(path).status_code == second.get(f"{API}/households/unknown").status_code == 404
        assert second.patch(path, json={"revision": 3, "name": "Changed"}, headers=other_headers).status_code == 404
    assert client.get(path).json() == cleared.json()


def test_competing_saves_only_accept_one_revision(client):
    headers = csrf_headers(register_and_sign_in(client).json())
    household = create_household(client, headers)
    path = f"{API}/households/{household['householdId']}"

    def save(name):
        return client.patch(path, json={"revision": 1, "name": name}, headers=headers)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(save, ("First edit", "Second edit")))
    accepted, stale = sorted(results, key=lambda response: response.status_code)
    assert accepted.status_code == 200 and accepted.json()["revision"] == 2
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "settings_revision_conflict"
    assert client.get(path).json() == accepted.json()
