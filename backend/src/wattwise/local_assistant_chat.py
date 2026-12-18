"""Opt-in, loopback-only sign-in and chat for two synthetic households."""
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from threading import Lock
from urllib.error import URLError
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import assistant_evaluation as assistant
from .config import REPO_ROOT, Settings
from .demo_assistant import DemoChatRequest

PREFIX = "/api/v1/demo/assistant"
COOKIE = "wattwise_demo_session"
LIFETIME = timedelta(hours=24)
ACCOUNTS = {
    "demo-a": ("wattwise-sample-a", "Sample household A", ("01", "02", "04", "05", "11", "25", "26")),
    "demo-b": ("wattwise-sample-b", "Sample household B", ("zeroBase",)),
    "demo-missing": ("wattwise-sample-missing", "Sample household · Missing tariff", ("01", "localMissingTariff")),
}


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=128)


@dataclass
class LocalSession:
    username: str
    csrf: str
    expires: datetime
    conversations: OrderedDict[UUID, list] = field(default_factory=OrderedDict)
    replies: OrderedDict[UUID, tuple] = field(default_factory=OrderedDict)


def local_chat_router(settings: Settings):
    router = APIRouter(prefix=PREFIX)
    bank = assistant.read(assistant.DATASET / "fixtures.json")
    bank["existing"]["localMissingTariff"] = REPO_ROOT / "docs/api/examples/assistant-v0.1/10-missing-tariff.json"
    sources = {name: assistant.FixtureSession(bank, {"fixtures": fixtures})
               for name, (_, _, fixtures) in ACCOUNTS.items()}
    # The variant preserves the usage readings but has its own tariff and run metadata.
    summary, billing = sources["demo-missing"].records
    summary[1]["meta"] = billing[1]["meta"].copy()
    sessions: OrderedDict[bytes, LocalSession] = OrderedDict()
    lock = Lock()

    def local(request: Request, *, mutation=False):
        origin = request.headers.get("origin")
        if (request.client is None or request.client.host not in {"127.0.0.1", "::1"}
                or request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
                or (mutation and origin not in settings.cors_origins)
                or (origin and origin not in settings.cors_origins)):
            raise HTTPException(403, "Local dashboard access required.")

    def token_key(request: Request):
        return sha256(request.cookies.get(COOKIE, "").encode()).digest()

    def authorized(request: Request, *, mutation=False):
        key = token_key(request)
        session = sessions.get(key)
        if session is None or session.expires <= datetime.now(timezone.utc):
            sessions.pop(key, None)
            raise HTTPException(401, "Sign in to continue.")
        if mutation and not compare_digest(session.csrf.encode(), request.headers.get("x-csrf-token", "").encode()):
            raise HTTPException(403, "Invalid session security token.")
        return session

    def identity(session: LocalSession):
        return {"username": session.username, "household": ACCOUNTS[session.username][1],
                "expiresAt": session.expires.isoformat(), "csrfToken": session.csrf}

    @router.post("/sessions")
    def sign_in(payload: SignIn, request: Request, response: Response):
        local(request, mutation=True)
        account = ACCOUNTS.get(payload.username)
        expected = account[0] if account else "invalid-sample-credential"
        matches = compare_digest(expected.encode(), payload.password.encode())
        if not account or not matches:
            raise HTTPException(401, "Invalid sign-in credentials.")
        token = token_urlsafe(32)
        session = LocalSession(payload.username, token_urlsafe(32), datetime.now(timezone.utc) + LIFETIME)
        with lock:
            sessions.pop(token_key(request), None)
            sessions[sha256(token.encode()).digest()] = session
            if len(sessions) > 64:
                sessions.popitem(last=False)
        response.set_cookie(COOKIE, token, max_age=int(LIFETIME.total_seconds()), path=PREFIX,
                            httponly=True, samesite="lax", secure=request.url.scheme == "https")
        return identity(session)

    @router.get("/session")
    def session_info(request: Request):
        local(request)
        with lock:
            return identity(authorized(request))

    @router.delete("/session", status_code=204)
    def sign_out(request: Request, response: Response):
        local(request, mutation=True)
        with lock:
            authorized(request, mutation=True)
            sessions.pop(token_key(request))
        response.delete_cookie(COOKIE, path=PREFIX)

    @router.post("/chat/messages")
    def chat(payload: DemoChatRequest, request: Request):
        local(request, mutation=True)
        with lock:
            session = authorized(request, mutation=True)
            cached = session.replies.get(payload.clientMessageId)
            if cached:
                if cached[0] != payload:
                    raise HTTPException(409, "Message identifier already in use.")
                return cached[1]
            conversation = payload.conversationId or uuid4()
            prior = session.conversations.get(conversation)
            if payload.conversationId and prior is None:
                raise HTTPException(404, "Conversation unavailable.")
            history = prior.copy() if prior is not None else []
        try:
            reply = assistant.answer_turn(sources[session.username], history, payload.message, payload.locale)
        except (URLError, TimeoutError, OSError, KeyError, TypeError, ValueError) as error:
            raise HTTPException(503, "The local assistant is temporarily unavailable.") from error
        reference_ids = []
        for item in reply["references"]:
            value = item.get("value")
            metric = value if isinstance(value, dict) and {"id", "value", "unit"} <= value.keys() else {}
            reference_ids.append({"id": item["id"], "sourceType": item.get("sourceType"),
                                  "sampleRunId": item.get("sampleRunId"),
                                  **{key: metric[key] for key in ("value", "unit", "period", "unavailableReason")
                                     if key in metric}})
        result = {"messageId": str(uuid4()), "clientMessageId": str(payload.clientMessageId),
                  "conversationId": str(conversation), "answerText": reply["answerText"],
                  "status": reply["status"], "locale": payload.locale, "references": reference_ids}
        with lock:
            if authorized(request, mutation=True) is not session:
                raise HTTPException(401, "Sign in to continue.")
            cached = session.replies.get(payload.clientMessageId)
            if cached:
                if cached[0] != payload:
                    raise HTTPException(409, "Message identifier already in use.")
                return cached[1]
            if session.conversations.get(conversation) is not prior:
                raise HTTPException(409, "Conversation changed. Please retry.")
            history.append({"user": payload.message, "assistant": result["answerText"]})
            session.conversations[conversation] = history[-12:]
            session.conversations.move_to_end(conversation)
            session.replies[payload.clientMessageId] = (payload, result)
            if len(session.conversations) > 16:
                session.conversations.popitem(last=False)
            if len(session.replies) > 64:
                session.replies.popitem(last=False)
        return result

    return router
