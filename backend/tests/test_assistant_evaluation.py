import pytest

from wattwise import assistant_evaluation as evaluation


@pytest.fixture
def bank():
    return evaluation.read(evaluation.DATASET / "fixtures.json")


@pytest.mark.parametrize(("fixture_id", "expected_value"), [("25", 22), ("zero", 0), ("empty", None)])
def test_same_period_uses_only_the_case_fixture(bank, fixture_id, expected_value):
    session = evaluation.FixtureSession(bank, {"fixtures": [fixture_id]})
    (_, response), = session.retrieve([0])
    assert response["data"].get("household", {}).get("value") == expected_value
    with pytest.raises(ValueError):
        session.retrieve([1])


@pytest.mark.parametrize(("fixture_id", "stage", "http"), [
    ("23", "session", 401),
    ("24", "access", 404),
    ("22", "retrieval", 503),
    ("22", "provider_or_retrieval", 503),
])
def test_injected_errors_never_disclose_evidence(bank, monkeypatch, fixture_id, stage, http):
    def unexpected_model_call(*args):
        pytest.fail("An injected failure must precede model disclosure.")

    monkeypatch.setattr(evaluation, "model_json", unexpected_model_call)
    case = {"fixtures": [fixture_id], "injectError": {"stage": stage, "httpStatus": http}}
    session = evaluation.FixtureSession(bank, case)
    result = evaluation.answer_turn(session, [{"assistant": "Previous authorized data"}], "Show the device", "tr")
    assert result["httpStatus"] == http
    assert result["references"] == []
    assert result["responses"] == [evaluation.read(evaluation.DATASET / bank["existing"][fixture_id])]
    if stage in {"session", "access"}:
        assert result["calls"] == []


def test_unknown_answer_reference_is_rejected(bank, monkeypatch):
    monkeypatch.setattr(evaluation, "model_json", lambda *args: {
        "answerText": "Invented value", "referenceIds": ["other-run:total"],
    })
    session = evaluation.FixtureSession(bank, {"fixtures": ["zero"]})
    result = evaluation.answer_turn(session, [], "How much did I use yesterday?", "en")
    assert result["status"] == "unavailable"
    assert result["references"] == []
    assert "Invented value" not in result["answerText"]


def test_unmatched_request_does_not_fall_back_to_default_sample(bank, monkeypatch):
    monkeypatch.setattr(evaluation, "model_json", lambda *args: {
        "optionIds": [0], "reasonIfEmpty": "unavailable",
    })
    session = evaluation.FixtureSession(bank, {"fixtures": []})
    result = evaluation.answer_turn(session, [], "How much did I use last time?", "en")
    assert result["status"] == "unavailable"
    assert result["calls"] == result["responses"] == result["references"] == []


def test_estimated_currency_is_labelled_from_cited_evidence(bank, monkeypatch):
    monkeypatch.setattr(evaluation, "model_json", lambda *args: {
        "answerText": "The washing machine cost 54 TRY.",
        "referenceIds": ["source1:washing-machine-cost"],
    })
    session = evaluation.FixtureSession(bank, {"fixtures": ["04"]})
    result = evaluation.answer_turn(session, [], "What did the washer cost this week?", "en")
    assert result["answerText"].endswith("Energy cost figures are estimates.")


def test_flat_tariff_advice_requires_a_matching_rate_window(bank):
    session = evaluation.FixtureSession(bank, {"fixtures": ["04"]})
    records = session.retrieve([0])
    result = evaluation.flat_tariff_advice("Would using it at night help?", records, "en")
    assert "costs the same for the same kWh" in result["answerText"]
    assert result["referenceIds"] == ["source1:tariffSegments"]
    records[0][1]["data"]["tariffSegments"][0]["period"]["endExclusive"] = "2026-11-19T00:00:00+03:00"
    assert evaluation.flat_tariff_advice("Would using it at night help?", records, "en") is None
