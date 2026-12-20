"""Thin WhatsApp Cloud API client (send text) + fakes for tests / offline dev."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from app.config import Settings, secret
from app.retry import RetryableError, retry_async

logger = logging.getLogger(__name__)


class WhatsAppError(Exception):
    """Non-retryable send failure (bad token, bad number, ...). Message never has secrets."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(f"WhatsApp API {status_code}: {message}")
        self.status_code = status_code


@dataclass
class SendResult:
    wa_message_id: str | None
    status: str  # "sent" | "simulated" | "logged"


class WhatsAppSender(Protocol):
    async def send_text(self, to: str, body: str) -> SendResult: ...


def _meta_error_message(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error") or {}
        return f"{err.get('type', '')} code={err.get('code', '')}: {err.get('message', '')}"
    except ValueError:
        return resp.text[:200]


class WhatsAppClient:
    """POST /{phone_number_id}/messages with retries on 429/5xx/network errors."""

    def __init__(
        self,
        settings: Settings,
        http: httpx.AsyncClient | None = None,
        base_delay: float = 0.5,
    ) -> None:
        token = secret(settings.whatsapp_access_token)
        if not token or not settings.whatsapp_phone_number_id:
            raise ValueError("WhatsApp credentials are not configured")
        self._token = token
        self._url = (
            f"{settings.whatsapp_api_base}/{settings.whatsapp_api_version}/"
            f"{settings.whatsapp_phone_number_id}/messages"
        )
        self._http = http or httpx.AsyncClient(timeout=15.0)
        self._retries = settings.whatsapp_max_retries
        self._base_delay = base_delay

    async def send_text(self, to: str, body: str) -> SendResult:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "text",
            "text": {"preview_url": False, "body": body[:4096]},
        }

        async def attempt() -> SendResult:
            try:
                resp = await self._http.post(
                    self._url, json=payload, headers={"Authorization": f"Bearer {self._token}"}
                )
            except httpx.TransportError as exc:
                raise RetryableError(f"network error: {type(exc).__name__}") from exc
            if resp.status_code == 429 or resp.status_code >= 500:
                retry_after = resp.headers.get("retry-after")
                raise RetryableError(
                    f"HTTP {resp.status_code}",
                    retry_after=float(retry_after) if retry_after else None,
                )
            if resp.status_code >= 400:
                raise WhatsAppError(resp.status_code, _meta_error_message(resp))
            messages = resp.json().get("messages") or [{}]
            return SendResult(wa_message_id=messages[0].get("id"), status="sent")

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
    """Records messages instead of sending them. Used in tests, the simulator and offline dev."""

    status: str = "simulated"
    sent: list[tuple[str, str]] = field(default_factory=list)

    async def send_text(self, to: str, body: str) -> SendResult:
        self.sent.append((to, body))
        logger.info("whatsapp (%s) -> %s: %s", self.status, to[-4:], body[:80])
        return SendResult(wa_message_id=None, status=self.status)


def build_whatsapp_sender(settings: Settings) -> WhatsAppSender:
    if settings.whatsapp_send_ready:
        return WhatsAppClient(settings)
    return FakeWhatsAppClient(status="logged")
