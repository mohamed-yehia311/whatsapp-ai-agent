"""Public demo mode (DEMO_MODE=true): quotas, welcome message, /reset, 24 h retention.

The demo number is public, so every protection here is about cost and privacy: per-number
daily message quota, a global daily LLM token budget, and automatic deletion of all
conversation data after DEMO_RETENTION_HOURS.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation, Customer
from app.ratelimit import Counter

logger = logging.getLogger(__name__)

DAY = 24 * 3600
RESET_COMMANDS = {"/reset", "reset", "/restart", "/مسح"}
# Left-to-right isolate around "/reset" so the slash does not jump to the end in RTL text.
_LTR = "\u2066/reset\u2069"
_BIDI_MARKS = "\u200e\u200f\u2066\u2067\u2068\u2069"

WELCOME = (
    "👋 أهلاً بك! أنا مساعد *تجريبي* لعيادة أسنان خيالية (عيادة الابتسامة).\n"
    "جرّب: اسأل عن الأسعار أو مواعيد العمل، احجز موعدًا أو ألغِه، أو اطلب التحدث مع موظف.\n"
    f"اكتب {_LTR} لبدء محادثة جديدة. المحادثات تُحذف تلقائيًا بعد 24 ساعة، "
    "فلا ترسل أي بيانات شخصية حقيقية."
)
RESET_REPLY = "تم مسح محادثتك وبياناتك ✅ ابدأ من جديد متى شئت."
DAILY_LIMIT_REPLY = "وصلت للحد اليومي لرسائل النسخة التجريبية 🙏 جرّب مرة أخرى غدًا."
BUDGET_REPLY = "انتهت ميزانية النسخة التجريبية لليوم 🙏 جرّب مرة أخرى غدًا."

Verdict = Literal["ok", "warn_daily", "silent", "budget"]


def is_reset(text: str | None) -> bool:
    # Copying the command from the welcome message may carry the invisible bidi marks along.
    cleaned = (text or "").translate({ord(c): None for c in _BIDI_MARKS}).strip().lower()
    return cleaned in RESET_COMMANDS


@dataclass
class DemoPolicy:
    counter: Counter
    daily_messages_per_number: int = 40
    daily_token_cap: int = 400_000

    async def check(self, wa_id: str) -> Verdict:
        count = await self.counter.hit(f"demo:msgs:{wa_id}", DAY)
        if count > self.daily_messages_per_number:
            return "warn_daily" if count == self.daily_messages_per_number + 1 else "silent"
        if await self.counter.get("demo:tokens", DAY) >= self.daily_token_cap:
            return "budget"
        return "ok"

    async def add_tokens(self, tokens: int) -> None:
        if tokens > 0:
            await self.counter.hit("demo:tokens", DAY, amount=tokens)


async def delete_customer_data(session: AsyncSession, customer_id: int) -> None:
    """Customer + conversations + messages + appointments (ON DELETE CASCADE)."""
    await session.execute(delete(Customer).where(Customer.id == customer_id))


async def purge_old_conversations(
    session: AsyncSession, retention_hours: int, *, now: datetime | None = None
) -> int:
    """Delete every customer whose latest activity is older than the retention window."""
    cutoff = (now or datetime.now(UTC)) - timedelta(hours=retention_hours)
    last_activity = (
        select(Conversation.customer_id)
        .group_by(Conversation.customer_id)
        .having(func.max(Conversation.last_message_at) < cutoff)
    )
    no_conversation = select(Customer.id).where(
        ~select(Conversation.id).where(Conversation.customer_id == Customer.id).exists(),
        Customer.created_at < cutoff,
    )
    result = await session.execute(
        delete(Customer).where(
            Customer.id.in_(last_activity.union(no_conversation).scalar_subquery())
        )
    )
    await session.commit()
    deleted = int(result.rowcount or 0)  # type: ignore[attr-defined]
    if deleted:
        logger.info("demo retention: deleted %d customers", deleted)
    return deleted
