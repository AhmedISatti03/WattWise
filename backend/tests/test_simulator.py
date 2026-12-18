from datetime import UTC, datetime, timedelta
import json

import pytest
from fastapi.testclient import TestClient

from wattwise.main import create_app
from wattwise.simulation_profile import Profile, frames
from wattwise.simulator import SimulationClient, SimulationError, execute, import_history, instant, main, options, stream

from test_ingestion import BASE, ORIGIN, event_for, owner, provision, results, submit

START = "2026-10-18T00:00:00+03:00"
HISTORY = "2026-10-18T00:03:00+03:00"
CUTOFF = "2026-10-18T00:07:00+03:00"


@pytest.fixture
def config(migrated):
    return migrated.model_copy(update={"cors_origins": [ORIGIN["Origin"]]})


def client_for(browser, writer, home, headers):
    api = SimulationClient(browser, writer, ORIGIN["Origin"], home.split("/")[-1])
    api.owner_headers.update(headers)
    return api


def new_run(api, run="fresh-run", scenario="normal", seed=481):
    return api.request("POST", api.home, {"runId": run, "scenario": scenario, "seed": seed,
                                         "historyStart": START, "historyEnd": HISTORY, "cutoffAt": CUTOFF})


class FakeClock:
    value = 0

    def monotonic(self):
        return self.value

    def sleep(self, seconds):
        self.value += seconds


def replay(api, run_id, speed=10, observe=None):
    clock = FakeClock()
    result = stream(api, run_id, speed, monotonic=clock.monotonic, sleep=clock.sleep, observe=observe)
    return result, clock.value


def query_readings(browser, home, run, device, *, coverage=False, start=START, end=None):
    end = end or (instant(CUTOFF) + timedelta(seconds=10)).isoformat()
    query = {"sampleRunId": run, "deviceId": device["deviceId"], "start": start, "endExclusive": end}
    if coverage:
        query["resolution"] = "hour"
    response = browser.get(f"{home}/readings" + ("/coverage" if coverage else ""), params=query)
    assert response.status_code == 200, response.text
    return response.json()


def test_seeded_generation_has_baselines_cadence_and_an_independent_remainder():
    manifest = Profile(481, "normal", "Europe/Istanbul", instant(START), instant(HISTORY), instant(CUTOFF))
    generated = list(frames(manifest))
    other = list(frames(Profile(711, "normal", "Europe/Istanbul", instant(START), instant(HISTORY), instant(CUTOFF))))
    assert generated == list(frames(manifest)) and generated != other
    assert len(generated) == 28
    assert generated[0].energy == (0, 0, 0, 0)
    assert (generated[1].at - generated[0].at).total_seconds() == 60
    assert (generated[-1].at - generated[-2].at).total_seconds() == 10
    assert all(generated[-1].energy[i] > generated[0].energy[i] for i in range(4))
    assert all(frame.powers[0] > sum(frame.powers[1:]) for frame in generated)
    assert generated[-1].energy[0] > sum(generated[-1].energy[1:])


def test_live_replay_is_speed_independent_and_frozen(config):
    app = create_app(config)
    with TestClient(app, base_url=BASE) as browser, TestClient(app, base_url=BASE) as writer:
        home, headers = owner(browser)
        api = client_for(browser, writer, home, headers)
        equivalent = []
        ids = []
        for run, speed in (("replay-one", 1), ("replay-ten", 10)):
            new_run(api, run)
            imported = import_history(api, run)
            assert imported["state"] == "ready" and imported["storedCount"] == imported["expectedHistoryCount"] == 16
            assert imported["collector"]["lastContactAt"] is None
            assert {item["status"] for item in imported["devices"].values()} == {"recorded"}
            status, duration = replay(api, run, speed)
            assert duration == 240 / speed
            assert status["state"] == "completed" and instant(status["clockAt"]) == instant(CUTOFF)
            assert status["storedCount"] == status["expectedFinalCount"] == 112
            assert status["collector"]["lastHeartbeatAt"] == status["clockAt"]
            assert api.state(run) == status and replay(api, run, speed)[0] == status
            series = {name: query_readings(browser, home, run, device)["items"] for name, device in status["devices"].items()}
            equivalent.append({name: [(r["observedAt"], r["powerW"], r["energyImportTotalKwh"]) for r in rows]
                               for name, rows in series.items()})
            ids.append({r["eventId"] for rows in series.values() for r in rows})
            energies = {name: query_readings(browser, home, run, device, coverage=True, end=CUTOFF)["total"]["value"]
                        for name, device in status["devices"].items()}
            assert energies["household"] > sum(value for name, value in energies.items() if name != "household")
        assert equivalent[0] == equivalent[1]
        assert not ids[0] & ids[1]


@pytest.mark.parametrize("scenario,expected", [("missing", 106), ("disconnect", 16), ("duplicate", 112), ("recovery", 112)])
def test_fault_scenarios_preserve_evidence_and_recover(config, scenario, expected, monkeypatch):
    app = create_app(config)
    with TestClient(app, base_url=BASE) as browser, TestClient(app, base_url=BASE) as writer:
        home, headers = owner(browser)
        api = client_for(browser, writer, home, headers)
        run = f"case-{scenario}"
        new_run(api, run, scenario)
        import_history(api, run)
        seen = {}
        duplicate_batches = []
        ingest = api.ingest

        def record(events, duplicate=False):
            ingest(events, duplicate)
            if duplicate:
                duplicate_batches.append(len(events))

        monkeypatch.setattr(api, "ingest", record)

        def observe(elapsed):
            if elapsed in (20, 30, 60, 70, 170, 180, 210, 240):
                seen[elapsed] = api.state(run)

        status, _ = replay(api, run, observe=observe)
        assert status["state"] == "completed" and status["storedCount"] == status["expectedFinalCount"] == expected
        if scenario == "missing":
            assert seen[20]["devices"]["fridge"]["status"] == "reporting"
            assert seen[30]["devices"]["fridge"]["status"] == "stale"
            assert seen[30]["devices"]["household"]["status"] == "reporting"
            assert seen[70]["devices"]["fridge"]["status"] == "reporting"
            a = (instant(HISTORY) + timedelta(seconds=30)).isoformat()
            b = (instant(HISTORY) + timedelta(seconds=60)).isoformat()
            test_gap = query_readings(browser, home, run, status["devices"]["fridge"], start=a, end=b, coverage=True)
            assert test_gap["total"]["value"] is None and len(test_gap["total"]["coverage"]["gaps"]) == 1
        if scenario in ("disconnect", "recovery"):
            assert seen[170]["collector"]["status"] == "reachable"
            assert seen[180]["collector"]["status"] == "unreachable"
            assert seen[180]["devices"]["household"]["status"] == "stale"
            assert seen[180]["storedCount"] == 16
        if scenario == "disconnect":
            assert status["collector"]["status"] == "unreachable" and status["devices"]["household"]["status"] == "stale"
        if scenario == "recovery":
            assert seen[210]["collector"]["status"] == "reachable"
            assert seen[210]["devices"]["household"]["status"] == "reporting" and seen[210]["storedCount"] == 100
            assert seen[210]["collector"]["lastHeartbeatAt"] == seen[180]["collector"]["lastHeartbeatAt"]
            assert seen[240]["collector"]["lastHeartbeatAt"] == status["clockAt"]
        if scenario == "duplicate":
            assert duplicate_batches == [4]


def test_stop_restart_and_resume_preserve_receipts_and_fence_writer(config):
    app = create_app(config)
    with TestClient(app, base_url=BASE) as browser, TestClient(app, base_url=BASE) as writer:
        home, headers = owner(browser)
        cookie = browser.cookies["wattwise_session"]
        api = client_for(browser, writer, home, headers)
        run = "resumable"
        new_run(api, run, "recovery")
        import_history(api, run)

        def pause(elapsed):
            if elapsed == 180:
                api.action(run, "stop")

        paused, _ = replay(api, run, observe=pause)
        assert paused["state"] == "paused" and paused["progressAt"] == paused["clockAt"]
        assert paused["storedCount"] == 16 and paused["collector"]["status"] == "unreachable"
        with pytest.raises(SimulationError) as fenced:
            api.writer("heartbeat")
        assert fenced.value.status == 401
        initial = query_readings(browser, home, run, paused["devices"]["household"])["items"]
    reopened = create_app(config)
    with TestClient(reopened, base_url=BASE) as browser, TestClient(reopened, base_url=BASE) as writer:
        browser.cookies.set("wattwise_session", cookie)
        api = client_for(browser, writer, home, headers)
        assert api.state(run) == paused
        completed, duration = replay(api, run)
        assert duration == 6 and completed["storedCount"] == 112
        assert completed["state"] == "completed" and completed["collector"]["status"] == "reachable"
        final = query_readings(browser, home, run, completed["devices"]["household"])["items"]
        assert final[:len(initial)] == initial


def test_scoped_reset_rejects_foreign_access_and_fences_ingestion(config):
    app = create_app(config)
    with TestClient(app, base_url=BASE) as browser, TestClient(app, base_url=BASE) as writer:
        home, headers = owner(browser)
        api = client_for(browser, writer, home, headers)
        protected = new_run(api, "other-run")
        import_history(api, "other-run")
        physical_collector, physical = provision(browser, home, headers, source="physical_device")
        at = datetime.now(UTC)
        assert results(submit(browser, physical_collector, event_for(physical_collector, physical, at.isoformat())))[0]["status"] == "accepted"
        run = "delete-run"
        created = new_run(api, run)
        import_history(api, run)
        api.start(run, "live")
        with TestClient(app, base_url=BASE) as other:
            other_home, other_headers = owner(other, "simulation-other@example.com")
            foreign = client_for(other, writer, other_home, other_headers)
            foreign.home = api.home
            with pytest.raises(SimulationError) as forbidden:
                foreign.action(run, "reset", {"confirmRunId": run})
            assert forbidden.value.status == 404
        with pytest.raises(SimulationError) as invalid:
            api.action(run, "reset", {"confirmRunId": "other-run"})
        assert invalid.value.status == 422
        assert api.action(run, "reset", {"confirmRunId": run}) == {"runId": run, "state": "reset", "deletedReadings": 16}
        with pytest.raises(SimulationError) as fenced:
            api.writer("heartbeat")
        assert fenced.value.status == 401
        query = {"sampleRunId": run, "deviceId": created["devices"]["household"]["deviceId"], "start": START, "endExclusive": CUTOFF}
        assert browser.get(f"{home}/readings", params=query).status_code == 404
        assert len(query_readings(browser, home, "other-run", protected["devices"]["household"])["items"]) == 4
        stored = browser.get(f"{home}/readings", params={"deviceId": physical["deviceId"],
                              "start": (at - timedelta(seconds=1)).isoformat(), "endExclusive": (at + timedelta(seconds=1)).isoformat()})
        assert stored.status_code == 200 and len(stored.json()["items"]) == 1
        with pytest.raises(SimulationError) as reused:
            new_run(api, run)
        assert reused.value.status == 409


def test_cli_commands_and_confirmation(config):
    app = create_app(config)
    with TestClient(app, base_url=BASE) as browser, TestClient(app, base_url=BASE) as writer:
        home, headers = owner(browser)
        api = client_for(browser, writer, home, headers)
        result = execute(options(["create", "cli-run", "--history-start", START, "--history-end", HISTORY,
                                  "--cutoff-at", CUTOFF]), api)
        assert result["seed"] == 481 and result["runId"] == "cli-run"
        assert execute(options(["import", "cli-run"]), api)["historyImported"]
        assert execute(options(["status", "cli-run"]), api)["storedCount"] == 16
        assert execute(options(["reset-demo", "cli-run", "--confirm-run", "cli-run"]), api)["deletedReadings"] == 16


def test_generate_writes_versioned_measurements_without_api(capsys):
    assert main(["generate", "--history-start", START, "--history-end", HISTORY, "--cutoff-at", CUTOFF]) == 0
    manifest, *observations = map(json.loads, capsys.readouterr().out.splitlines())
    assert manifest["scenarioVersion"] == "1" and manifest["seed"] == 481
    assert len(observations) == 28
    assert observations[0]["streams"]["household"]["energyImportTotalKwh"] == 0
    assert instant(observations[-1]["observedAt"]) == instant(CUTOFF)
