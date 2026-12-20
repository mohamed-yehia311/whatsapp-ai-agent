"""Fixed-window counters in Redis (per-customer rate limits, daily demo quotas)."""

from __future__ import annotations

import time
from typing import Protocol

from redis.asyncio import Redis


class Counter(Protocol):
    async def hit(self, key: str, window_s: int, amount: int = 1) -> int: ...

    async def get(self, key: str, window_s: int) -> int: ...


class RedisCounter:
    """`hit` adds to the counter of the current window and returns the new total.

    Fixed windows (key includes the window number) need one INCRBY + EXPIRE, are atomic in a
    pipeline (MULTI/EXEC), and expire on their own.
    """

    def __init__(self, redis: Redis, prefix: str = "rl") -> None:
        self.redis = redis
        self.prefix = prefix

    def _key(self, key: str, window_s: int) -> str:
        return f"{self.prefix}:{key}:{int(time.time() // window_s)}"

    async def hit(self, key: str, window_s: int, amount: int = 1) -> int:
        k = self._key(key, window_s)
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.incrby(k, amount)
            pipe.expire(k, window_s + 5)
            total, _ = await pipe.execute()
        return int(total)

    async def get(self, key: str, window_s: int) -> int:
        value = await self.redis.get(self._key(key, window_s))
        return int(value or 0)
