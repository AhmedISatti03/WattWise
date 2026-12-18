from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

import simplejson as json
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .transport import OffsetTimestamp

Source = Literal["synthetic", "physical_device"]
Scope = Literal["household", "appliance"]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200,
                                         pattern=r"^[^\x00]+$")]
RunId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{1,128}$")]
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[^\x00]+$")]
EVENT_SOURCE = {"synthetic": "simulated", "physical_device": "physical_device"}


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def timestamp(value: datetime | None) -> str | None:
    return None if value is None else utc(value).isoformat().replace("+00:00", "Z")


def encode(value) -> str:
    return json.dumps(value, use_decimal=True, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def normalize_instant(value: datetime) -> datetime:
    try:
        return utc(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError("Use an instant that can be represented in UTC.") from exc


ScenarioInstant = Annotated[OffsetTimestamp, AfterValidator(normalize_instant)]


class IngestionModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CollectorCreate(IngestionModel):
    name: Label
    sourceType: Source


class DeviceCreate(CollectorCreate):
    collectorId: Identifier
    scope: Scope
    model: Label | None = None


class RunClock(IngestionModel):
    clockAt: ScenarioInstant


class ScheduledReset(IngestionModel):
    deviceId: Identifier
    observedAt: ScenarioInstant


class RunCreate(RunClock):
    runId: RunId
    collectorId: Identifier
    resetSchedule: list[ScheduledReset] = Field(default_factory=list, max_length=1000)


class ResetEvidence(IngestionModel):
    kind: Literal["simulated_reset", "device_reset"]
    previous_event_id: UUID


class ReadingEvent(IngestionModel):
    event_id: UUID
    collector_id: Identifier
    device_id: Identifier
    measurement_scope: Scope
    source_kind: Literal["simulated", "physical_device"]
    sample_run_id: RunId | None
    device_measured_at: OffsetTimestamp | None
    collected_at: OffsetTimestamp
    timestamp_basis: Literal["device_measurement", "collector_observation"]
    power_w: Decimal | None
    energy_import_total_kwh: Decimal | None
    counter_epoch: Annotated[int, Field(strict=True, ge=0, le=2147483647)]
    quality_flags: list[Literal["partial_measurement", "counter_reset"]]
    reset_evidence: ResetEvidence | None

    @property
    def observed_at(self) -> datetime:
        return utc(self.device_measured_at or self.collected_at)


class RejectedReading(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def event_id_from(value) -> str | None:
    if isinstance(value, str) and len(value) == 36:
        try:
            normalized = str(UUID(value))
            if normalized == value.lower():
                return normalized
        except ValueError:
            pass
    return None


MEASUREMENTS = ("power_w", "energy_import_total_kwh")
TIME_FIELDS = {"device_measured_at", "collected_at", "timestamp_basis"}


def valid_measurement(value) -> bool:
    if type(value) not in (int, Decimal):
        return False
    number = Decimal(value)
    # Preserve decimal input across storage and arithmetic, within the interoperable JSON number range.
    return number.is_finite() and number >= 0 and number.adjusted() <= 308 and number.as_tuple().exponent >= -324 and float(number) != float("inf")


def parse_event(raw: dict) -> ReadingEvent:
    if any(any(term in key.lower() for term in ("energy", "power", "kwh", "export", "voltage", "current", "unit"))
           for key in raw.keys() - ReadingEvent.model_fields.keys()):
        raise RejectedReading("unsupported_measurement", "Send only active import power in W and imported energy in kWh.")
    if all(name in raw for name in MEASUREMENTS):
        values = [raw[name] for name in MEASUREMENTS if raw[name] is not None]
        if not values or any(not valid_measurement(value) for value in values):
            raise RejectedReading("invalid_reading_value", "Send at least one finite, nonnegative numeric measurement.")
    try:
        event = ReadingEvent.model_validate(raw)
    except ValidationError as exc:
        paths = {error["loc"][0] for error in exc.errors() if error["loc"]}
        if paths & TIME_FIELDS:
            raise RejectedReading("invalid_observation_time", "Use offset-bearing observation and collection timestamps.") from exc
        raise RejectedReading("invalid_event", "Check the reading fields and event identity.") from exc
    if (event.device_measured_at is not None) != (event.timestamp_basis == "device_measurement"):
        raise RejectedReading("invalid_observation_time", "Match device timestamp presence to the declared timestamp basis.")
    try:
        utc(event.collected_at)
        event.observed_at
    except (OverflowError, ValueError) as exc:
        raise RejectedReading("invalid_observation_time", "Use timestamps that can be represented in UTC.") from exc
    if len(set(event.quality_flags)) != len(event.quality_flags):
        raise RejectedReading("invalid_event", "Send each quality flag only once.")
    if (event.power_w is None or event.energy_import_total_kwh is None) and "partial_measurement" not in event.quality_flags:
        raise RejectedReading("invalid_event", "Use partial_measurement when power or energy is absent.")
    if (event.reset_evidence is not None) != ("counter_reset" in event.quality_flags):
        raise RejectedReading("reset_evidence_required", "Send both a reset marker and its evidence for a counter reset.")
    if event.reset_evidence is not None and not event_id_from(raw["reset_evidence"]["previous_event_id"]):
        raise RejectedReading("reset_evidence_required", "Use the preceding counter's event UUID in reset evidence.")
    return event
