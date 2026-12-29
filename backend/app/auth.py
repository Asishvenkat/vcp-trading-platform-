"""Opaque, expiring sessions. Hashes are invalidated on credential or mode change."""

import hashlib
import secrets
import time
from collections import defaultdict, deque
from threading import Lock

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import delete
from sqlalchemy.orm import Session

from .db import Login

router = APIRouter(prefix="/api/auth")
COOKIE = "pivot_session"
LIFETIME = 12 * 60 * 60
hasher = PasswordHasher()


class Credentials(BaseModel):
    username: str = Field(default="", max_length=120)
    password: SecretStr = Field(default=SecretStr(""), max_length=512)
    demo: bool = False


def digest(value: str):
    return hashlib.sha256(value.encode()).hexdigest()


def identity(settings):
    return digest(
        settings.operator_name
        + "|"
        + (
            settings.password_hash.get_secret_value()
            if settings.password_hash
            else "demo"
        )
    )


def signed_in(state, token: str | None) -> bool:
    if not token or len(token) > 100:
        return False
    with Session(state.store.engine) as db:
        login = db.get(Login, digest(token))
        return bool(
            login
            and login.expires > time.time()
            and login.identity == identity(state.settings)
        )


def require(request: Request):
    if not signed_in(request.app.state, request.cookies.get(COOKIE)):
        raise HTTPException(401, "Please sign in again")


class Attempts:
    def __init__(self):
        self.requests = defaultdict(deque)
        self.lock = Lock()

    def check(self, key):
        with self.lock:
            now = time.monotonic()
            recent = self.requests[key]
            while recent and recent[0] < now - 60:
                recent.popleft()
            if len(recent) >= 10:
                raise HTTPException(429, "Wait a minute before signing in again")
            recent.append(now)


@router.get("")
def auth_status(request: Request):
    state = request.app.state
    return {
        "demo": not state.settings.password_hash,
        "authenticated": signed_in(state, request.cookies.get(COOKIE)),
    }


@router.post("/login")
def login(request: Request, response: Response, data: Credentials):
    state = request.app.state
    settings = state.settings
    state.attempts.check(request.client.host if request.client else "local")
    valid = data.demo and not settings.password_hash
    if settings.password_hash and not data.demo:
        try:
            valid = hasher.verify(
                settings.password_hash.get_secret_value(),
                data.password.get_secret_value(),
            )
            valid = valid and data.username == settings.operator_name
        except (VerificationError, InvalidHashError):
            valid = False
    if not valid:
        raise HTTPException(401, "Invalid login")
    token = secrets.token_urlsafe(32)
    with state.store.transaction() as db:
        db.execute(
            delete(Login).where(
                (Login.expires <= time.time())
                | (Login.digest == digest(request.cookies.get(COOKIE, "")))
            )
        )
        db.add(
            Login(
                digest=digest(token),
                expires=time.time() + LIFETIME,
                identity=identity(settings),
            )
        )
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="strict",
        max_age=LIFETIME,
    )
    return {"authenticated": True}


@router.post("/logout")
def logout(request: Request, response: Response):
    with request.app.state.store.transaction() as db:
        db.execute(
            delete(Login).where(Login.digest == digest(request.cookies.get(COOKIE, "")))
        )
    response.delete_cookie(COOKIE)
    return {"authenticated": False}
