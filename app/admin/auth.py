"""Admin authentication: bcrypt password hashes + short-lived HS256 JWTs.

The JWT is accepted from `Authorization: Bearer …` (API clients) or from the HttpOnly
`admin_token` cookie set by the dashboard login form.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings, secret
from app.db.models import AdminUser
from app.db.session import get_session

COOKIE_NAME = "admin_token"
ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    if len(password.encode()) > 72:
        raise ValueError("password must be at most 72 bytes (bcrypt limit)")
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode()[:72], password_hash.encode())
    except ValueError:
        return False


def _jwt_secret(settings: Settings) -> str:
    value = secret(settings.jwt_secret)
    if not value:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "admin disabled: JWT_SECRET not set"
        )
    return value


def create_token(admin: AdminUser, settings: Settings) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(admin.id),
        "biz": admin.business_id,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_ttl_minutes),
    }
    return jwt.encode(payload, _jwt_secret(settings), algorithm=ALGORITHM)


@dataclass(frozen=True)
class CurrentAdmin:
    id: int
    business_id: int


class NotAuthenticated(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            status.HTTP_401_UNAUTHORIZED,
            "not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _token_from(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.cookies.get(COOKIE_NAME)


def decode_token(token: str, settings: Settings) -> CurrentAdmin:
    try:
        payload = jwt.decode(
            token,
            _jwt_secret(settings),
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub", "biz"]},
        )
        return CurrentAdmin(id=int(payload["sub"]), business_id=int(payload["biz"]))
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise NotAuthenticated() from exc


async def current_admin(request: Request) -> CurrentAdmin:
    token = _token_from(request)
    if not token:
        raise NotAuthenticated()
    return decode_token(token, get_settings())


async def authenticate(session: AsyncSession, email: str, password: str) -> AdminUser | None:
    admin = await session.scalar(select(AdminUser).where(AdminUser.email == email.strip().lower()))
    if admin is None:
        # Same work as a real check, so response time does not reveal which emails exist.
        verify_password(password, "$2b$12$" + "x" * 53)
        return None
    return admin if verify_password(password, admin.password_hash) else None


SessionDep = Depends(get_session)
AdminDep = Depends(current_admin)
