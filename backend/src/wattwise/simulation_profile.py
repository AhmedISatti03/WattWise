from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import blake2b
from typing import Literal
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from .ingestion_models import timestamp

VERSION = "1"
HISTORY_STEP = 60
LIVE_STEP = 10
HEARTBEAT_STEP = 60
DEVICE_STALE = 30
COLLECTOR_UNREACHABLE = 180
RECOVERY_AT = 210
FRIDGE_RETURNS_AT = 70
DUPLICATE_AT = 30
STREAMS = ("household", "ac", "fridge", "dishwasher")
DEVICE_NAMES = ("Household monitor", "Air conditioner", "Fridge", "Dishwasher")
Scenario = Literal["normal", "missing", "disconnect", "duplicate", "recovery"]
SCENARIO_MINIMUM = {"normal": 10, "missing": FRIDGE_RETURNS_AT, "disconnect": COLLECTOR_UNREACHABLE,
                    "duplicate": DUPLICATE_AT, "recovery": RECOVERY_AT}


@dataclass(frozen=True)
class Profile:
    seed: int
    scenario: Scenario
    timezone: str
    history_start: datetime
    history_end: datetime
    cutoff: datetime

    @property
    def history_seconds(self) -> int:
        return int((self.history_end - self.history_start).total_seconds())

    @property
    def live_seconds(self) -> int:
        return int((self.cutoff - self.history_end).total_seconds())

    def expected_count(self, *, live: bool) -> int:
        history_count = (self.history_seconds // HISTORY_STEP + 1) * len(STREAMS)
        if not live or self.scenario == "disconnect":
            return history_count
        omitted = (FRIDGE_RETURNS_AT // LIVE_STEP - 1) if self.scenario == "missing" else 0
        return history_count + self.live_seconds // LIVE_STEP * len(STREAMS) - omitted


def valid_range(profile: Profile) -> bool:
    history = (profile.history_end - profile.history_start).total_seconds()
    live = (profile.cutoff - profile.history_end).total_seconds()
    return (HISTORY_STEP <= history <= 366 * 24 * 3600 and history % HISTORY_STEP == 0
            and SCENARIO_MINIMUM[profile.scenario] <= live <= 24 * 3600 and live % LIVE_STEP == 0)


def reachable(scenario: Scenario, elapsed: int) -> bool:
    return elapsed == 0 or scenario not in ("disconnect", "recovery") or (scenario == "recovery" and elapsed >= RECOVERY_AT)


def records_stream(scenario: Scenario, stream: str, elapsed: int) -> bool:
    return not (scenario == "missing" and stream == "fridge" and 0 < elapsed < FRIDGE_RETURNS_AT)


def sample_id(collector_id: str, run_id: str, stream: str, at: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"wattwise:simulation:{VERSION}:{collector_id}:{run_id}:{stream}:{at}"))


@dataclass(frozen=True)
class Frame:
    at: datetime
    powers: tuple[int, int, int, int]
    energy: tuple[Decimal, Decimal, Decimal, Decimal]

    def values(self, profile: Profile):
        elapsed = (self.at - profile.history_end).total_seconds()
        for index, stream in enumerate(STREAMS):
            if records_stream(profile.scenario, stream, elapsed):
                yield stream, self.powers[index], self.energy[index]


def load_at(at: datetime, zone: ZoneInfo, seed: int, day_parameters: dict) -> tuple[int, int, int, int]:
    local = at.astimezone(zone)
    day = local.date()
    if day not in day_parameters:
        day_parameters[day] = blake2b(f"{seed}:{day.isoformat()}".encode(), digest_size=5).digest()
    cooling, fridge_cycle, wash_start, base, evening = day_parameters[day]
    minute = local.hour * 60 + local.minute
    ac = 18 * (42 + cooling % 28) if 11 * 60 <= minute < 23 * 60 and (minute + cooling) % 26 < 13 + cooling % 7 else 18
    fridge = 18 * (7 if (minute + fridge_cycle) % 41 < 13 else 1)
    wash_elapsed = minute - (18 * 60 + wash_start % 110)
    dishwasher = 18 * (58 if 0 <= wash_elapsed < 18 else 9 if wash_elapsed < 70 and wash_elapsed >= 0 else 1)
    other = 18 * (8 + base % 6 + (5 if 6 * 60 <= minute < 9 * 60 else 0)
                  + (10 + evening % 8 if 17 * 60 <= minute < 23 * 60 else 0) + (minute // 15 + base) % 5)
    return ac + fridge + dishwasher + other, ac, fridge, dishwasher


def frames(profile: Profile):
    """Yield cumulative active import built from 10-second load intervals."""
    zone = ZoneInfo(profile.timezone)
    day_parameters = {}
    watt_seconds = [0] * len(STREAMS)
    at = profile.history_start
    while at <= profile.cutoff:
        powers = load_at(at, zone, profile.seed, day_parameters)
        elapsed = int((at - profile.history_start).total_seconds())
        if at >= profile.history_end or elapsed % HISTORY_STEP == 0:
            yield Frame(at, powers, tuple(Decimal(value) / 3_600_000 for value in watt_seconds))
        if at == profile.cutoff:
            break
        for index, power in enumerate(powers):
            watt_seconds[index] += power * LIVE_STEP
        at += timedelta(seconds=LIVE_STEP)


def reading_events(frame: Frame, profile: Profile, run_id: str, collector_id: str, device_ids: dict[str, str]) -> list[dict]:
    at = timestamp(frame.at)
    return [
        {"event_id": sample_id(collector_id, run_id, stream, at),
         "collector_id": collector_id, "device_id": device_ids[stream], "measurement_scope": "household" if stream == "household" else "appliance",
         "source_kind": "simulated", "sample_run_id": run_id, "device_measured_at": None, "collected_at": at,
         "timestamp_basis": "collector_observation", "power_w": power, "energy_import_total_kwh": energy,
         "counter_epoch": 0, "quality_flags": [], "reset_evidence": None}
        for stream, power, energy in frame.values(profile)
    ]
