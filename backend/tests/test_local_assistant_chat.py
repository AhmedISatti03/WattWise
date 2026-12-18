from urllib.error import URLError
from uuid import uuid4

from fastapi.testclient import TestClient

from wattwise import assistant_evaluation
from wattwise.config import Settings
from wattwise.main import create_app


PREFIX = "/api/v1/demo/assistant"
ORIGIN = "http://127.0.0.1:5173"


def browser(app):
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000),
                      headers={"Origin": ORIGIN})


def sign_in(client, name):
    response = client.post(f"{PREFIX}/sessions", json={"username": f"demo-{name}", "password": f"wattwise-sample-{name}"})
    assert response.status_code == 200
    assert "HttpOnly" in response.headers["set-cookie"]
    assert response.headers["cache-control"] == "no-store"
    return {"X-CSRF-Token": response.json()["csrfToken"]}


def test_sample_accounts_cannot_share_evidence_conversations_or_cached_replies(monkeypatch):
    observed = []

    def resolve(owned, history, prompt, locale):
        metric = next(response["data"]["household"] for _, response in owned.records
                      if response["data"].get("household"))
        observed.append(metric["value"])
        return {"answerText": f"{metric['value']} kWh", "status": "answered", "references": [{"id": metric["id"]}]}

    monkeypatch.setattr(assistant_evaluation, "answer_turn", resolve)
    app = create_app(Settings(enable_local_assistant=True))
    payload = {"clientMessageId": str(uuid4()), "conversationId": None,
               "message": "How much did we use this week?", "locale": "en"}
    path = f"{PREFIX}/chat/messages"
    with browser(app) as a, browser(app) as b:
        assert a.post(path, json=payload).status_code == 401
        a_headers, b_headers = sign_in(a, "a"), sign_in(b, "b")
        assert a.post(path, json=payload).status_code == 403
        bad_origin = {**a_headers, "Origin": "http://localhost:12345"}
        assert a.post(path, json=payload, headers=bad_origin).status_code == 403
        first = a.post(path, json=payload, headers=a_headers).json()
        assert first["answerText"] == "84 kWh"
        foreign = dict(payload, conversationId=first["conversationId"])
        assert b.post(path, json=foreign, headers=b_headers).status_code == 404
        assert b.post(path, json={**payload, "householdId": "demo-a"}, headers=b_headers).status_code == 422
        second = b.post(path, json=payload, headers=b_headers).json()
        assert second["answerText"] == "10 kWh"
        assert second["conversationId"] != first["conversationId"]
        assert observed == [84, 10]
        old_cookie = a.cookies.get("wattwise_demo_session")
        assert a.delete(f"{PREFIX}/session", headers=a_headers).status_code == 204
        a.cookies.set("wattwise_demo_session", old_cookie)
        assert a.post(path, json=payload, headers=a_headers).status_code == 401
        assert a.get(f"{PREFIX}/session").status_code == 401


def test_backend_provider_error_leaves_overview_working(monkeypatch):
    def unavailable(*args):
        raise URLError("Ollama unavailable")

    monkeypatch.setattr(assistant_evaluation, "answer_turn", unavailable)
    app = create_app(Settings(enable_local_assistant=True, enable_demo_api=True))
    with browser(app) as user:
        headers = sign_in(user, "a")
        payload = {"clientMessageId": str(uuid4()), "conversationId": None, "message": "What did I use?", "locale": "en"}
        assert user.post(f"{PREFIX}/chat/messages", json=payload, headers=headers).status_code == 503
        assert user.get("/api/v1/demo/overview").status_code == 200


def test_official_bill_distinguishes_energy_only_forecast_from_full_bill():
    bank = assistant_evaluation.read(assistant_evaluation.DATASET / "fixtures.json")
    session = assistant_evaluation.FixtureSession(bank, {"fixtures": ["01", "04", "05"]})
    answer = assistant_evaluation.answer_turn(session, [], "What will my official electricity bill be?", "en")
    assert "official electricity bill is unavailable" in answer["answerText"]
    assert "energy-only cost forecast" in answer["answerText"]
    assert "1350 TRY" in answer["answerText"]
    assert "excluding other bill charges" in answer["answerText"]
