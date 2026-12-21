"""Decides which chats the bot may answer. The number is personal: silence is the default.

A chat opens when a message contains a keyword, and closes when the sender writes "stop", when
the owner answers in that chat, or after hours without messages. Everything else is dropped in
the webhook: not stored, not queued, not sent to the LLM.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from redis.asyncio import Redis

from app.whatsapp.guard import SendGuard

STOP_WORDS = {"stop", "وقف", "قف"}

Verdict = Literal["start", "continue", "stop", "ignore"]


class ChatGate:
    def __init__(
        self, redis: Redis, keywords: Iterable[str], active_s: int, guard: SendGuard
    ) -> None:
        self.redis = redis
        self.guard = guard
        self.keywords = [k.casefold() for k in keywords]
        self.active_s = active_s

    @staticmethod
    def _key(wa_id: str) -> str:
        return f"chat:{wa_id}"

    async def check(
        self, wa_ids: list[str], text: str | None, *, simulated: bool = False
    ) -> Verdict:
        """`wa_ids`: every id WhatsApp uses for this sender (number and hidden id)."""
        said = (text or "").strip().casefold()
        active = bool(await self.redis.exists(*map(self._key, wa_ids)))
        if active and said in STOP_WORDS:
            await self.close_chat(wa_ids)
            return "stop"
        if not active and not any(k in said for k in self.keywords):
            return "ignore"
        if not simulated and (
            await self.guard.paused() or (not active and not await self.guard.may_open_chat())
        ):
            return "ignore"
        async with self.redis.pipeline(transaction=True) as pipe:
            for wa_id in wa_ids:
                # The value lists all ids, so closing by any of them closes the chat.
                pipe.set(self._key(wa_id), " ".join(wa_ids), ex=self.active_s)
            await pipe.execute()
        return "continue" if active else "start"

    async def close_chat(self, wa_ids: Iterable[str]) -> bool:
        """Returns True if the bot was active in this chat."""
        ids = set(wa_ids)
        for linked in await self.redis.mget([self._key(i) for i in ids]) if ids else []:
            if linked:
                ids.update((linked.decode() if isinstance(linked, bytes) else linked).split())
        return bool(ids and await self.redis.delete(*map(self._key, ids)))

    async def aclose(self) -> None:
        await self.redis.aclose()
