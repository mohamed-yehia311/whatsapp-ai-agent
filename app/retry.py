"""Retry with exponential backoff + full jitter, shared by the WhatsApp and LLM clients."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)


class RetryableError(Exception):
    """Raise (or subclass) this for failures worth retrying: 429, 5xx, network errors."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def backoff_delay(attempt: int, base: float, cap: float, rng: random.Random | None = None) -> float:
    """Full jitter: uniform(0, min(cap, base * 2**attempt)). Spreads out retry storms."""
    r = rng or random
    return r.uniform(0, min(cap, base * (2**attempt)))


async def retry_async[T](
    fn: Callable[[], Awaitable[T]],
    *,
    retries: int,
    base_delay: float = 0.5,
    max_delay: float = 20.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    what: str = "call",
) -> T:
    """Run `fn`; on RetryableError wait and retry up to `retries` extra times."""
    attempt = 0
    while True:
        try:
            return await fn()
        except RetryableError as exc:
            if attempt >= retries:
                raise
            delay = backoff_delay(attempt, base_delay, max_delay)
            if exc.retry_after is not None:
                delay = max(delay, min(exc.retry_after, max_delay))
            logger.warning(
                "%s failed (%s); retry %d/%d in %.2fs", what, exc, attempt + 1, retries, delay
            )
            await sleep(delay)
            attempt += 1
