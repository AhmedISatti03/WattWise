import hashlib
import math
import re
import secrets
import time
from collections import deque
from datetime import UTC, datetime
from threading import Lock
from typing import Annotated
from urllib.parse import urlsplit
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr
from sqlalchemy import delete, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError

from .api_errors import ApiError
from .config import LOOPBACK_HOSTS
from .db import account_sessions, accounts, households

router = APIRouter(prefix="/api/v1", tags=["accounts and sessions"])
COOKIE_NAME = "wattwise_session"
COOKIE_PATH = "/api/v1"
SESSION_SECONDS = 24 * 60 * 60
SIGN_IN_LIMIT = 10
SIGN_IN_WINDOW = 60
OPAQUE_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
PASSWORD_HASHER = PasswordHasher()
DUMMY_PASSWORD_HASH = PASSWORD_HASHER.hash(secrets.token_urlsafe(32))


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: SecretStr


class Registration(SignIn):
    password: Annotated[SecretStr, Field(min_length=15, max_length=128)]


class UserResponse(BaseModel):
    userId: str
    email: EmailStr


class RegistrationResponse(BaseModel):
    user: UserResponse
    householdId: None = None


class SessionResponse(BaseModel):
    user: UserResponse
    householdId: str | None
    expiresAt: datetime
    csrfToken: str


class SignInThrottle:
    def __init__(self):
        self.lock = Lock()
        self.attempts: dict[str, deque[float]] = {}
        self.expirations: deque[tuple[float, str]] = deque()

    def check(self, client: str):
        with self.lock:
            now = time.monotonic()
            while self.expirations and self.expirations[0][0] <= now:
                _, expired_client = self.expirations.popleft()
                series = self.attempts[expired_client]
                series.popleft()
                if not series:
                    del self.attempts[expired_client]
            series = self.attempts.setdefault(client, deque())
            if len(series) >= SIGN_IN_LIMIT:
                raise ApiError(429, "sign_in_throttled", "Wait before trying to sign in again.",
                               retry_after=math.ceil(series[0] - now))
            expires = now + SIGN_IN_WINDOW
            series.append(expires)
            self.expirations.append((expires, client))


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def secure_transport(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    settings = request.app.state.settings
    if (settings.allow_insecure_loopback and request.url.scheme == "http"
            and request.url.hostname in LOOPBACK_HOSTS and request.client
            and request.client.host in LOOPBACK_HOSTS):
        return False
    raise ApiError(403, "secure_transport_required", "Use HTTPS or the configured loopback development API.")


def check_browser_origin(request: Request):
    secure = secure_transport(request)
    origin = request.headers.get("origin")
    if (origin not in request.app.state.account_origins or (not secure and (
            urlsplit(origin).scheme != "http" or urlsplit(origin).hostname != request.url.hostname
    ))):
        raise ApiError(403, "origin_forbidden", "Use an allowed WattWise frontend origin.")


def session_record(request: Request) -> RowMapping:
    secure_transport(request)
    token = request.cookies.get(COOKIE_NAME, "")
    if OPAQUE_TOKEN.fullmatch(token):
        query = (
            select(account_sessions, accounts.c.email, households.c.id.label("household_id"))
            .join(accounts, accounts.c.id == account_sessions.c.account_id)
            .outerjoin(households, households.c.account_id == accounts.c.id)
            .where(account_sessions.c.token_hash == token_hash(token),
                   account_sessions.c.expires_at > int(time.time()))
        )
        with request.app.state.engine.connect() as conn:
            session = conn.execute(query).mappings().one_or_none()
        if session is not None:
            return session
    raise ApiError(401, "session_required", "Sign in to continue.")


Session = Annotated[RowMapping, Depends(session_record)]


def check_session_mutation(request: Request, session: Session) -> RowMapping:
    check_browser_origin(request)
    supplied_token = request.headers.get("x-csrf-token", "")
    if not secrets.compare_digest(supplied_token.encode(), session.csrf_token.encode()):
        raise ApiError(403, "csrf_invalid", "Refresh your session before trying again.")
    return session


SessionMutation = Annotated[RowMapping, Depends(check_session_mutation)]


@router.post("/accounts", status_code=201, dependencies=[Depends(check_browser_origin)])
def register(request: Request, body: Registration) -> RegistrationResponse:
    email = body.email.casefold()
    user = UserResponse(userId=str(uuid4()), email=email)
    password_hash = PASSWORD_HASHER.hash(body.password.get_secret_value())
    try:
        with request.app.state.engine.begin() as conn:
            conn.execute(insert(accounts).values(id=user.userId, email=email, password_hash=password_hash))
    except IntegrityError as exc:
        raise ApiError(409, "account_conflict", "An account with this email already exists.") from exc
    return RegistrationResponse(user=user)


def session_response(account_id: str, email: str, household_id: str | None,
                     expires_at: int, csrf_token: str) -> SessionResponse:
    return SessionResponse(user=UserResponse(userId=account_id, email=email), householdId=household_id,
                           expiresAt=datetime.fromtimestamp(expires_at, UTC), csrfToken=csrf_token)


@router.post("/sessions", dependencies=[Depends(check_browser_origin)])
def sign_in(request: Request, response: Response, body: SignIn) -> SessionResponse:
    request.app.state.sign_in_throttle.check(request.client.host if request.client else "unknown")
    engine = request.app.state.engine
    query = (
        select(accounts, households.c.id.label("household_id"))
        .outerjoin(households, households.c.account_id == accounts.c.id)
        .where(accounts.c.email == body.email.casefold())
    )
    with engine.connect() as conn:
        account = conn.execute(query).mappings().one_or_none()
    password = body.password.get_secret_value()
    stored_hash = DUMMY_PASSWORD_HASH if account is None else account.password_hash
    valid = False
    if 15 <= len(password) <= 128:
        try:
            valid = PASSWORD_HASHER.verify(stored_hash, password)
        except VerifyMismatchError:
            pass
    if account is None or not valid:
        raise ApiError(401, "invalid_credentials", "Check your email and password.")

    token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    now = int(time.time())
    expires_at = now + SESSION_SECONDS
    replacement_hash = None
    if PASSWORD_HASHER.check_needs_rehash(stored_hash):
        replacement_hash = PASSWORD_HASHER.hash(password)
    with engine.begin() as conn:
        if replacement_hash is not None:
            conn.execute(update(accounts).where(accounts.c.id == account.id, accounts.c.password_hash == stored_hash)
                         .values(password_hash=replacement_hash))
        conn.execute(delete(account_sessions).where(account_sessions.c.expires_at <= now))
        conn.execute(insert(account_sessions).values(token_hash=token_hash(token), account_id=account.id,
                                                      csrf_token=csrf_token, expires_at=expires_at))
    response.set_cookie(COOKIE_NAME, token, max_age=SESSION_SECONDS, path=COOKIE_PATH,
                        secure=secure_transport(request), httponly=True, samesite="lax")
    return session_response(account.id, account.email, account.household_id, expires_at, csrf_token)


@router.get("/session")
def restore_session(session: Session) -> SessionResponse:
    return session_response(session.account_id, session.email, session.household_id,
                            session.expires_at, session.csrf_token)


@router.delete("/session", status_code=204)
def logout(request: Request, response: Response, session: SessionMutation) -> None:
    with request.app.state.engine.begin() as conn:
        conn.execute(delete(account_sessions).where(account_sessions.c.token_hash == session.token_hash))
    response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH, secure=secure_transport(request), httponly=True, samesite="lax")
