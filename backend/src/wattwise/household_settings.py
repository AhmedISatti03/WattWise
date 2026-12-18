from datetime import UTC, datetime, time
from decimal import Decimal
from typing import Annotated, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, field_validator
from pydantic_core import PydanticCustomError
from sqlalchemy import Connection, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError
from typing_extensions import Required, TypedDict

from .accounts import Session, SessionMutation
from .api_errors import ApiError
from .db import households
from .transport import OffsetTimestamp

router = APIRouter(prefix="/api/v1/households", tags=["household settings"])


def require_household_name(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Enter a household name without null characters.")
    return value


HouseholdName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1),
                          AfterValidator(require_household_name)]
TimezoneName = Annotated[str, StringConstraints(min_length=1)]
BudgetValue = Annotated[str, StringConstraints(pattern=r"^[0-9]+\.[0-9]{2}$")]
TariffRate = Annotated[str, StringConstraints(pattern=r"^[0-9]+\.[0-9]{6}$")]
SETTINGS_COLUMNS = {"name": "name", "timezone": "timezone", "billingCycle": "billing_cycle",
                    "budget": "budget", "tariff": "tariff"}
SETUP_REQUIREMENTS = (
    ("billingCycle", "billing_cycle_missing", "Set the billing cycle for cycle-dependent results."),
    ("budget", "budget_missing", "Set a cycle budget for comparisons."),
    ("tariff", "tariff_missing", "Set an energy tariff for monetary results."),
)


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BillingCycle(SettingsBody):
    start: OffsetTimestamp
    endExclusive: OffsetTimestamp


class Budget(SettingsBody):
    value: BudgetValue
    unit: Literal["TRY"]
    chargeBasis: Literal["energy_only"]

    @field_validator("value")
    @classmethod
    def positive_value(cls, value: str) -> str:
        if not Decimal(value) > 0:
            raise PydanticCustomError("must_be_positive", "Enter a budget greater than zero.")
        return value


class FlatTariff(SettingsBody):
    kind: Literal["fictional_flat_energy"]
    currency: Literal["TRY"]
    ratePerKwh: TariffRate
    effectiveFrom: OffsetTimestamp
    effectiveUntilExclusive: OffsetTimestamp | None
    source: Literal["synthetic"]
    includedComponents: tuple[Literal["energy"]]
    excludedComponents: tuple[Literal["other_invoice_charges"]]


class HouseholdCreate(SettingsBody):
    name: HouseholdName
    timezone: TimezoneName
    billingCycle: BillingCycle | None = None
    budget: Budget | None = None
    tariff: FlatTariff | None = None


class HouseholdPatch(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")

    revision: Required[Annotated[int, Field(strict=True, ge=1)]]
    name: HouseholdName
    timezone: TimezoneName
    billingCycle: BillingCycle | None
    budget: Budget | None
    tariff: FlatTariff | None


class SetupRequirement(BaseModel):
    field: str
    code: str
    message: str


class SetupCompleteness(BaseModel):
    status: Literal["complete", "incomplete"]
    missingFields: list[SetupRequirement]


class HouseholdResponse(HouseholdCreate):
    householdId: str
    revision: int
    createdAt: datetime
    updatedAt: datetime
    setupCompleteness: SetupCompleteness


def invalid_field(path: str, code: str, message: str) -> ApiError:
    return ApiError(422, "validation_error", "Check the request fields.",
                    field_errors=[{"path": path, "code": code, "message": message}])


def require_cycle_boundary(value: datetime, zone: ZoneInfo, path: str):
    try:
        local = value.astimezone(zone)
        if (value.time() == time.min and local.time() == time.min
                and local.date() == value.date() and local.utcoffset() == value.utcoffset()):
            return
    except (OverflowError, ValueError):
        pass
    raise invalid_field(path, "invalid_local_boundary", "Use midnight with the household timezone's offset on that date.")


def validate_household(settings: HouseholdCreate):
    try:
        zone = ZoneInfo(settings.timezone)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise invalid_field("timezone", "invalid_timezone", "Choose a valid IANA timezone such as Europe/Istanbul.") from exc
    cycle = settings.billingCycle
    if cycle is not None:
        require_cycle_boundary(cycle.start, zone, "billingCycle.start")
        require_cycle_boundary(cycle.endExclusive, zone, "billingCycle.endExclusive")
        if cycle.endExclusive <= cycle.start:
            raise invalid_field("billingCycle.endExclusive", "period_order", "Choose an end after the billing cycle start.")
    tariff = settings.tariff
    if tariff is not None and tariff.effectiveUntilExclusive is not None:
        if tariff.effectiveUntilExclusive <= tariff.effectiveFrom:
            raise invalid_field("tariff.effectiveUntilExclusive", "period_order", "Choose an end after the tariff start.")


def saved_settings(row: RowMapping) -> dict:
    return {field: row[column] for field, column in SETTINGS_COLUMNS.items()}


def household_response(row: RowMapping) -> HouseholdResponse:
    settings = saved_settings(row)
    missing = [SetupRequirement(field=field, code=code, message=message)
               for field, code, message in SETUP_REQUIREMENTS if settings[field] is None]
    return HouseholdResponse(
        **settings, householdId=row.id, revision=row.revision,
        createdAt=row.created_at.replace(tzinfo=UTC) if row.created_at.tzinfo is None else row.created_at,
        updatedAt=row.updated_at.replace(tzinfo=UTC) if row.updated_at.tzinfo is None else row.updated_at,
        setupCompleteness=SetupCompleteness(status="incomplete" if missing else "complete", missingFields=missing),
    )


def owned_household(conn: Connection, household_id: str, account_id: str) -> RowMapping:
    row = conn.execute(select(households).where(households.c.id == household_id,
                                               households.c.account_id == account_id)).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "not_found", "Household not found.")
    return row


def require_revision(revision_matches: bool):
    if not revision_matches:
        raise ApiError(409, "settings_revision_conflict", "Settings have changed. Reload the latest revision before saving.")


@router.post("", status_code=201)
def create_household(request: Request, body: HouseholdCreate, session: SessionMutation) -> HouseholdResponse:
    validate_household(body)
    values = body.model_dump(mode="json")
    now = datetime.now(UTC)
    try:
        with request.app.state.engine.begin() as conn:
            row = conn.execute(insert(households).values(
                id=str(uuid4()), account_id=session.account_id, revision=1, created_at=now, updated_at=now,
                **{column: values[field] for field, column in SETTINGS_COLUMNS.items()},
            ).returning(households)).mappings().one()
    except IntegrityError as exc:
        raise ApiError(409, "household_exists", "This account already has a household.") from exc
    return household_response(row)


@router.get("/{household_id}")
def get_household(request: Request, household_id: str, session: Session) -> HouseholdResponse:
    with request.app.state.engine.connect() as conn:
        return household_response(owned_household(conn, household_id, session.account_id))


@router.patch("/{household_id}")
def patch_household(request: Request, household_id: str, body: HouseholdPatch,
                    session: SessionMutation) -> HouseholdResponse:
    revision = body["revision"]
    changes = {field: body[field] for field in SETTINGS_COLUMNS if field in body}
    with request.app.state.engine.begin() as conn:
        current = owned_household(conn, household_id, session.account_id)
        require_revision(current.revision == revision)
        proposed = HouseholdCreate.model_validate(saved_settings(current) | changes)
        validate_household(proposed)
        values = proposed.model_dump(mode="json")
        row = conn.execute(
            update(households).where(households.c.id == household_id,
                                     households.c.account_id == session.account_id,
                                     households.c.revision == revision)
            .values(revision=revision + 1, updated_at=datetime.now(UTC),
                    **{SETTINGS_COLUMNS[field]: values[field] for field in changes})
            .returning(households)
        ).mappings().one_or_none()
        require_revision(row is not None)
    return household_response(row)
