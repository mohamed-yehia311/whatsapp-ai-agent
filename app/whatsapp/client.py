"""WAHA client that writes like a careful person + fake for tests / offline dev."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.config import Settings, secret
from app.retry import RetryableError, retry_async
from app.whatsapp.guard import SendGuard
from app.whatsapp.parser import to_chat_id

logger = logging.getLogger(__name__)

# The request surely did not reach WhatsApp, so sending again cannot duplicate the message.
_SAFE_TO_RETRY = {429, 502, 503, 504}


class WhatsAppError(Exception):
    """Send failure (not connected, bad key, ...). Message never has secrets."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(f"WAHA {status_code}: {message}")
        self.status_code = status_code


@dataclass
class SendResult:
    wa_message_id: str | None
    status: str  # "sent" | "simulated" | "logged"


class WhatsAppSender(Protocol):
    async def send_text(self, to: str, body: str) -> SendResult: ...


def error_message(resp: httpx.Response) -> str:
    try:
        data = resp.json()
    except ValueError:
        return resp.text[:200]
    if isinstance(data, dict):
        return str(data.get("message") or data.get("error") or data)[:200]
    return str(data)[:200]


def _message_id(data: Any) -> str | None:
    """Engines return the id as a string or as {"_serialized": "..."}."""
    raw = data.get("id") if isinstance(data, dict) else None
    if isinstance(raw, dict):
        raw = raw.get("_serialized") or raw.get("id")
    return str(raw) if raw else None


def typing_seconds(body: str) -> float:
    """How long to show "typing": longer for longer texts, never exactly the same."""
    return min(1.5 + len(body) / 60, 7.0) * random.uniform(0.8, 1.3)  # noqa: S311 - not a secret


class WahaClient:
    """Read receipt -> typing -> POST /api/sendText, one message at a time.

    Retries only when the message cannot have been sent already.
    """

    def __init__(
        self,
        settings: Settings,
        http: httpx.AsyncClient | None = None,
        base_delay: float = 0.5,
        guard: SendGuard | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        key = secret(settings.waha_api_key)
        if not key:
            raise ValueError("WAHA_API_KEY is not configured")
        self._headers = {"X-Api-Key": key}
        self._api = f"{settings.waha_url.rstrip('/')}/api"
        self._guard = guard
        self._sleep = sleep
        self._one_at_a_time = asyncio.Lock()
        self._session = settings.waha_session
        self._http = http or httpx.AsyncClient(timeout=30.0)
        self._retries = settings.waha_max_retries
        self._base_delay = base_delay

    async def _presence(self, action: str, chat_id: str) -> None:
        """Read receipt / typing indicator. Nice to have: a failure must not block the reply."""
        try:
            await self._http.post(
                f"{self._api}/{action}",
                json={"session": self._session, "chatId": chat_id},
                headers=self._headers,
            )
        except httpx.HTTPError as exc:
            logger.info("%s failed: %s", action, type(exc).__name__)

    async def send_text(self, to: str, body: str) -> SendResult:
        async with self._one_at_a_time:
            if self._guard and (reason := await self._guard.refusal()):
                raise WhatsAppError(429, reason)
            chat_id = to_chat_id(to)
            await self._presence("sendSeen", chat_id)
            await self._presence("startTyping", chat_id)
            await self._sleep(typing_seconds(body))
            await self._presence("stopTyping", chat_id)
            try:
                return await self._send(chat_id, body)
            except WhatsAppError as exc:
                if self._guard:
                    await self._guard.check_error(str(exc))
                raise

    async def _send(self, chat_id: str, body: str) -> SendResult:
        payload = {
            "session": self._session,
            "chatId": chat_id,
            "text": body[:4096],
            "linkPreview": False,
        }

        async def attempt() -> SendResult:
            try:
                resp = await self._http.post(
                    f"{self._api}/sendText", json=payload, headers=self._headers
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                raise RetryableError(f"network error: {type(exc).__name__}") from exc
            except httpx.TransportError as exc:
                # e.g. read timeout: it may have been sent; a retry could send it twice.
                raise WhatsAppError(504, f"no answer: {type(exc).__name__}") from exc
            if resp.status_code in _SAFE_TO_RETRY:
                raise RetryableError(f"HTTP {resp.status_code}")
            if resp.status_code >= 400:
                raise WhatsAppError(resp.status_code, error_message(resp))
            try:
                data = resp.json()
            except ValueError:
                data = None
            return SendResult(wa_message_id=_message_id(data), status="sent")

        try:
            return await retry_async(
                attempt, retries=self._retries, base_delay=self._base_delay, what="whatsapp send"
            )
        except RetryableError as exc:
            raise WhatsAppError(503, f"gave up after retries: {exc}") from exc

    async def aclose(self) -> None:
        await self._http.aclose()


@dataclass
class FakeWhatsAppClient:
    """Records messages instead of sending them. Used in tests, load tests and offline dev."""

    status: str = "simulated"
    sent: list[tuple[str, str]] = field(default_factory=list)

    async def send_text(self, to: str, body: str) -> SendResult:
        self.sent.append((to, body))
        logger.info("whatsapp (%s) -> %s: %s", self.status, to[-4:], body[:80])
        return SendResult(wa_message_id=None, status=self.status)


def build_whatsapp_sender(settings: Settings, guard: SendGuard | None = None) -> WhatsAppSender:
    if settings.waha_api_key:
        return WahaClient(settings, guard=guard)
    return FakeWhatsAppClient(status="logged")
