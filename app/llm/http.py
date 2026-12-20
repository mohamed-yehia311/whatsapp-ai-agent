"""Shared HTTP plumbing for LLM providers: POST JSON with retry/backoff on 429/5xx."""

from __future__ import annotations

import re
from typing import Any

import httpx

from app.llm.base import LLMError
from app.retry import RetryableError, retry_async

_RETRY_DELAY = re.compile(r"^(\d+(?:\.\d+)?)s$")


def _retry_after(resp: httpx.Response) -> float | None:
    header = resp.headers.get("retry-after")
    if header:
        try:
            return float(header)
        except ValueError:
            return None
    # Gemini puts it in the body: error.details[].retryDelay = "17s"
    try:
        details = resp.json().get("error", {}).get("details", [])
    except ValueError:
        return None
    for d in details if isinstance(details, list) else []:
        match = _RETRY_DELAY.match(str(d.get("retryDelay", "")))
        if match:
            return float(match.group(1))
    return None


def error_message(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error")
    except ValueError:
        return resp.text[:300]
    if isinstance(err, dict):
        return str(err.get("message") or err.get("status") or err)[:300]
    return str(err)[:300]


async def post_json(
    http: httpx.AsyncClient,
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    *,
    retries: int,
    base_delay: float,
    what: str,
) -> dict[str, Any]:
    async def attempt() -> dict[str, Any]:
        try:
            resp = await http.post(url, json=payload, headers=headers)
        except httpx.TransportError as exc:
            raise RetryableError(f"network error: {type(exc).__name__}") from exc
        if resp.status_code == 429 or resp.status_code >= 500:
            raise RetryableError(f"HTTP {resp.status_code}", retry_after=_retry_after(resp))
        if resp.status_code >= 400:
            raise LLMError(
                f"{what} HTTP {resp.status_code}: {error_message(resp)}", resp.status_code
            )
        data: dict[str, Any] = resp.json()
        return data

    try:
        return await retry_async(
            attempt, retries=retries, base_delay=base_delay, max_delay=20.0, what=what
        )
    except RetryableError as exc:
        raise LLMError(f"{what} gave up after {retries} retries: {exc}", 429) from exc
