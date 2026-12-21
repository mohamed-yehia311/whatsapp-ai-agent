"""Decides which chats the bot may answer. Runs in the webhook, before anything is stored.

With keywords in data/profile.json, a chat opens only when a message contains one. With none,
every direct chat is answered. Either way the bot keeps out of a chat for a while when the owner
writes in it, or when the sender writes "stop"; and it never answers the owner's own number.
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
        self,
        redis: Redis,
        keywords: Iterable[str],
        active_s: int,
        guard: SendGuard,
        owner_ids: Iterable[str] = (),
    ) -> None:
        self.redis = redis
        self.guard = guard
        self.keywords = [k.casefold() for k in keywords]
        self.active_s = active_s
        self.owner_ids = {i for i in owner_ids if i}

    @staticmethod
    def _chat(wa_id: str) -> str:
        return f"chat:{wa_id}"

    @staticmethod
    def _muted(wa_id: str) -> str:
        return f"muted:{wa_id}"

    async def check(
        self, wa_ids: list[str], text: str | None, *, simulated: bool = False
    ) -> Verdict:
        """`wa_ids`: every id WhatsApp uses for this sender (number and hidden id)."""
        if self.owner_ids & set(wa_ids):
            return "ignore"
        if await self.redis.exists(*map(self._muted, wa_ids)):
            return "ignore"
        said = (text or "").strip().casefold()
        active = bool(await self.redis.exists(*map(self._chat, wa_ids)))
        if said in STOP_WORDS and (active or not self.keywords):
            await self.mute(wa_ids)
            return "stop"
        if not active and self.keywords and not any(k in said for k in self.keywords):
            return "ignore"
        if not simulated and (
            await self.guard.paused() or (not active and not await self.guard.may_open_chat())
        ):
            return "ignore"
        async with self.redis.pipeline(transaction=True) as pipe:
            for wa_id in wa_ids:
                # The value lists all ids, so muting by any of them reaches the others.
                pipe.set(self._chat(wa_id), " ".join(wa_ids), ex=self.active_s)
            await pipe.execute()
        return "continue" if active else "start"

    async def mute(self, wa_ids: Iterable[str]) -> bool:
        """Keep out of this chat for `active_s`. Returns True if the bot was talking in it."""
        ids = set(wa_ids)
        for linked in await self.redis.mget([self._chat(i) for i in ids]) if ids else []:
            if linked:
                ids.update((linked.decode() if isinstance(linked, bytes) else linked).split())
        if not ids:
            return False
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.delete(*map(self._chat, ids))
            for wa_id in ids:
                pipe.set(self._muted(wa_id), "1", ex=self.active_s)
            was_active, *_ = await pipe.execute()
        return bool(was_active)

    async def aclose(self) -> None:
        await self.redis.aclose()
