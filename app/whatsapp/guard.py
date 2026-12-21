"""Limits that protect the number from being reported or banned."""

from __future__ import annotations

import logging
import re

from redis.asyncio import Redis

from app.config import Settings
from app.ratelimit import RedisCounter

logger = logging.getLogger(__name__)

DAY = 24 * 3600
PAUSE_KEY = "wa:paused"
# WhatsApp's own warnings before a ban: too many new contacts (463), quota used up (475).
_RESTRICTED = re.compile(r"\berror (463|475)\b")


class SendGuard:
    def __init__(self, redis: Redis, max_per_day: int, max_new_chats_per_day: int) -> None:
        self.redis = redis
        self.counter = RedisCounter(redis, prefix="wa")
        self.max_per_day = max_per_day
        self.max_new_chats_per_day = max_new_chats_per_day

    async def paused(self) -> bool:
        return bool(await self.redis.exists(PAUSE_KEY))

    async def refusal(self) -> str | None:
        """Why nothing may be sent right now, or None. Counts the message when it may."""
        if await self.paused():
            return "paused after a WhatsApp restriction"
        if await self.counter.hit("sent", DAY) > self.max_per_day:
            return "daily message limit reached"
        return None

    async def may_open_chat(self) -> bool:
        if await self.counter.hit("new_chats", DAY) <= self.max_new_chats_per_day:
            return True
        logger.warning("daily limit of new chats reached")
        return False

    async def check_error(self, message: str) -> None:
        """Stop everything for a day at the first sign of a restriction. Never re-link then."""
        if _RESTRICTED.search(message):
            await self.redis.set(PAUSE_KEY, "1", ex=DAY)
            logger.error("WhatsApp restricted this number: the bot is paused for 24 hours")


def build_guard(settings: Settings, redis: Redis) -> SendGuard:
    return SendGuard(redis, settings.max_messages_per_day, settings.max_new_chats_per_day)
