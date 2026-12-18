"""Generate and replay synthetic WattWise households through the HTTP API."""

import argparse
from datetime import datetime, timedelta
from getpass import getpass
import os
import sys
import time
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

import httpx

from .ingestion_models import encode, timestamp, utc
from .simulation_profile import (
    DUPLICATE_AT, HEARTBEAT_STEP, RECOVERY_AT, SCENARIO_MINIMUM, VERSION, Profile, frames, reachable,
    reading_events, valid_range,
)

BATCH_SIZE = 100


class SimulationError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def instant(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("Use an ISO timestamp with a timezone offset.")
    return utc(result)


def load_profile(status: dict) -> Profile:
    if status["scenarioVersion"] != VERSION:
        raise SimulationError("Use the generator version recorded on the simulation run.")
    return Profile(status["seed"], status["scenario"], status["timezone"], instant(status["historyStart"]),
                   instant(status["historyEnd"]), instant(status["cutoffAt"]))


class SimulationClient:
    def __init__(self, owner_client, writer_client, origin: str, household_id: str):
        self.owner_client = owner_client
        self.writer_client = writer_client
        self.owner_headers = {"Origin": origin}
        self.writer_headers = {}
        self.home = f"/api/v1/households/{quote(household_id, safe='')}/simulations"

    def request(self, method: str, path: str, body=None, *, writer=False, retry=False) -> dict:
        client = self.writer_client if writer else self.owner_client
        headers = (self.writer_headers if writer else self.owner_headers).copy()
        if body is not None:
            headers["Content-Type"] = "application/json"
        attempts = 4 if retry else 1
        for attempt in range(attempts):
            try:
                response = client.request(method, path, content=None if body is None else encode(body), headers=headers)
            except httpx.TransportError as exc:
                if attempt == attempts - 1:
                    raise SimulationError(f"{method} {path} could not reach the API.") from exc
            else:
                if 200 <= response.status_code < 300:
                    return response.json()
                if response.status_code != 503 or attempt == attempts - 1:
                    try:
                        error = response.json().get("error", {})
                    except ValueError:
                        error = {}
                    raise SimulationError(f"{method} {path}: {response.status_code} {error.get('message', '')}".rstrip(),
                                          response.status_code)
            time.sleep(.25 * 2**attempt)

    def run_path(self, run_id: str, suffix: str = "") -> str:
        return f"{self.home}/{quote(run_id, safe='')}{suffix}"

    def state(self, run_id: str) -> dict:
        return self.request("GET", self.run_path(run_id), retry=True)

    def action(self, run_id: str, action: str, body=None) -> dict:
        return self.request("POST", self.run_path(run_id, f"/{action}"), body)

    def start(self, run_id: str, phase: str) -> dict:
        started = self.action(run_id, "start", {"phase": phase})
        self.writer_headers = {"Authorization": f"Bearer {started.pop('token')}"}
        return started

    def writer(self, action: str, body=None, method="POST") -> dict:
        return self.request(method, f"/api/v1/simulator/{action}", body, writer=True, retry=True)

    def ingest(self, events: list[dict], duplicate=False):
        response = self.request("POST", "/api/v1/collector/readings/batch", {"schema_version": 1, "events": events},
                                writer=True, retry=True)
        accepted = {"already_stored"} if duplicate else {"accepted", "already_stored"}
        outcomes = response["results"]
        if len(outcomes) != len(events):
            raise SimulationError("The API returned a different number of acknowledgements than submitted readings.")
        for index, (event, outcome) in enumerate(zip(events, outcomes, strict=True)):
            if (outcome["eventIndex"] != index or outcome["eventId"] != event["event_id"]
                    or outcome["status"] not in accepted):
                raise SimulationError(f"Reading {index} at {event['collected_at']} failed: {outcome['code'] or outcome['status']}.")


def finish_or_recover(api: SimulationClient, run_id: str, expected: str) -> dict:
    try:
        return api.writer("finish")
    except SimulationError as exc:
        if exc.status not in (None, 401, 503):
            raise
        status = api.state(run_id)
        if status["state"] == expected and status["historyImported"]:
            return status
        raise


def abort(api: SimulationClient, run_id: str, error: SimulationError) -> dict:
    if error.status == 401:
        try:
            status = api.state(run_id)
            if status["state"] == "paused":
                return status
        except SimulationError:
            pass
    try:
        api.writer("failure")
    except SimulationError:
        pass
    raise error


def import_history(api: SimulationClient, run_id: str) -> dict:
    current = api.state(run_id)
    if current["historyImported"]:
        return current
    profile = load_profile(current)
    started = api.start(run_id, "history")
    progress = instant(started["progressAt"]) if started["progressAt"] else None
    device_ids = {name: value["deviceId"] for name, value in started["devices"].items()}
    batch = []
    last_frame = None
    try:
        for frame in frames(profile):
            if frame.at > profile.history_end:
                break
            if progress is not None and frame.at <= progress:
                continue
            batch.extend(reading_events(frame, profile, run_id, started["collectorId"], device_ids))
            last_frame = frame.at
            if len(batch) >= BATCH_SIZE:
                api.ingest(batch)
                api.writer("progress", {"at": timestamp(last_frame)}, method="PUT")
                batch.clear()
        if batch:
            api.ingest(batch)
            api.writer("progress", {"at": timestamp(last_frame)}, method="PUT")
        return finish_or_recover(api, run_id, "ready")
    except KeyboardInterrupt:
        return api.action(run_id, "stop")
    except SimulationError as exc:
        return abort(api, run_id, exc)


def stream(api: SimulationClient, run_id: str, speed: int, *, monotonic=time.monotonic, sleep=time.sleep, observe=None) -> dict:
    current = api.state(run_id)
    if current["state"] == "completed":
        return current
    profile = load_profile(current)
    started = api.start(run_id, "live")
    progress = instant(started["progressAt"])
    device_ids = {name: value["deviceId"] for name, value in started["devices"].items()}
    buffered = []
    anchor = None
    try:
        if progress == instant(started["clockAt"]) == profile.history_end:
            api.writer("heartbeat")
        for frame in frames(profile):
            if frame.at <= profile.history_end:
                continue
            elapsed = int((frame.at - profile.history_end).total_seconds())
            link_up = reachable(profile.scenario, elapsed)
            events = reading_events(frame, profile, run_id, started["collectorId"], device_ids)
            if profile.scenario == "recovery" and not link_up and progress < profile.history_end + timedelta(seconds=RECOVERY_AT):
                buffered.extend(events)
            if frame.at <= progress:
                continue
            if anchor is None:
                anchor = monotonic()
            delay = anchor + (frame.at - progress).total_seconds() / speed - monotonic()
            if delay > 0:
                sleep(delay)
            api.writer("clock", {"at": timestamp(frame.at)}, method="PUT")
            if link_up:
                api.ingest(buffered + events)
                buffered.clear()
                if profile.scenario == "duplicate" and elapsed == DUPLICATE_AT:
                    api.ingest(events, duplicate=True)
                if elapsed % HEARTBEAT_STEP == 0:
                    api.writer("heartbeat")
            api.writer("progress", {"at": timestamp(frame.at)}, method="PUT")
            if observe is not None:
                observe(elapsed)
        return finish_or_recover(api, run_id, "completed")
    except KeyboardInterrupt:
        return api.action(run_id, "stop")
    except SimulationError as exc:
        return abort(api, run_id, exc)


def options(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default=os.getenv("WATTWISE_SIM_API_URL", "http://localhost:8100"))
    parser.add_argument("--origin", default=os.getenv("WATTWISE_SIM_ORIGIN", "http://localhost:5173"))
    parser.add_argument("--email", default=os.getenv("WATTWISE_SIM_EMAIL"))
    parser.add_argument("--household", default=os.getenv("WATTWISE_SIM_HOUSEHOLD"))
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("generate", "create", "import", "stream", "stop", "replay", "status", "reset-demo"):
        command = commands.add_parser(name)
        if name != "generate":
            command.add_argument("run_id")
        if name in ("create", "generate"):
            command.add_argument("--seed", type=int, default=481)
            command.add_argument("--scenario", choices=SCENARIO_MINIMUM, default="normal")
            command.add_argument("--history-start", default="2026-10-18T00:00:00+03:00")
            command.add_argument("--history-end", default="2026-11-17T14:30:00+03:00")
            command.add_argument("--cutoff-at")
        if name == "generate":
            command.add_argument("--timezone", default="Europe/Istanbul")
        if name in ("stream", "replay"):
            command.add_argument("--speed", type=int, choices=(1, 10), default=1)
        if name == "reset-demo":
            command.add_argument("--confirm-run", required=True)
    return parser.parse_args(argv)


def chosen_profile(args, timezone="Europe/Istanbul") -> Profile:
    end = instant(args.history_end)
    cutoff = instant(args.cutoff_at) if args.cutoff_at else end + timedelta(minutes=4)
    profile = Profile(args.seed, args.scenario, timezone, instant(args.history_start), end, cutoff)
    if not valid_range(profile) or not 0 <= profile.seed <= 2**53 - 1:
        raise ValueError("Use a supported seed, whole-minute history and a 10-second live range long enough for the scenario.")
    ZoneInfo(profile.timezone)
    return profile


def execute(args, api: SimulationClient):
    if args.command == "create":
        chosen = chosen_profile(args)
        return api.request("POST", api.home, {"runId": args.run_id, "seed": chosen.seed, "scenario": chosen.scenario,
                                             "historyStart": timestamp(chosen.history_start), "historyEnd": timestamp(chosen.history_end),
                                             "cutoffAt": timestamp(chosen.cutoff)}, retry=True)
    if args.command == "import":
        return import_history(api, args.run_id)
    if args.command == "replay":
        imported = import_history(api, args.run_id)
        if not imported["historyImported"]:
            return imported
    if args.command in ("stream", "replay"):
        return stream(api, args.run_id, args.speed)
    if args.command == "status":
        return api.state(args.run_id)
    if args.command == "stop":
        return api.action(args.run_id, "stop")
    return api.action(args.run_id, "reset", {"confirmRunId": args.confirm_run})


def main(argv=None) -> int:
    args = options(argv)
    try:
        if args.command == "generate":
            profile = chosen_profile(args, args.timezone)
            print(encode({"scenarioVersion": VERSION, "sourceType": "synthetic", "seed": profile.seed,
                          "scenario": profile.scenario, "timezone": profile.timezone,
                          "historyStart": timestamp(profile.history_start), "historyEnd": timestamp(profile.history_end),
                          "cutoffAt": timestamp(profile.cutoff)}))
            for frame in frames(profile):
                print(encode({"observedAt": timestamp(frame.at), "sourceType": "synthetic", "streams": {
                    stream_name: {"powerW": power, "energyImportTotalKwh": energy}
                    for stream_name, power, energy in frame.values(profile)
                }}))
            return 0
        if not args.email:
            raise ValueError("Supply the owner email through --email or WATTWISE_SIM_EMAIL.")
        url = urlsplit(args.api_url)
        if (url.username is not None or url.hostname is None or url.scheme not in ("http", "https")
                or url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1", "::1")):
            raise ValueError("Use an HTTPS API URL or an explicitly configured HTTP loopback API.")
        password = os.getenv("WATTWISE_SIM_PASSWORD") or getpass("WattWise password: ")
        with httpx.Client(base_url=args.api_url, timeout=20) as owner, httpx.Client(base_url=args.api_url, timeout=20) as writer:
            api = SimulationClient(owner, writer, args.origin, args.household or "")
            session = api.request("POST", "/api/v1/sessions", {"email": args.email, "password": password})
            api.owner_headers["X-CSRF-Token"] = session["csrfToken"]
            household_id = args.household or session["householdId"]
            if not household_id:
                raise SimulationError("Create a household for this account before using the simulator.")
            api.home = f"/api/v1/households/{quote(household_id, safe='')}/simulations"
            print(encode(execute(args, api)))
        return 0
    except (ValueError, SimulationError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
