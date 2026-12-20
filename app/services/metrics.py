"""Operational metrics computed from the database (no extra metrics stack needed)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_SQL = text(
    """
    SELECT
      count(*) FILTER (WHERE direction = 'in')                        AS inbound,
      count(*) FILTER (WHERE direction = 'out' AND sender = 'bot')    AS bot_replies,
      count(*) FILTER (WHERE direction = 'out' AND delivery_status = 'failed') AS failed_sends,
      percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms)
        FILTER (WHERE latency_ms IS NOT NULL)                         AS p50,
      percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)
        FILTER (WHERE latency_ms IS NOT NULL)                         AS p95,
      percentile_cont(0.99) WITHIN GROUP (ORDER BY latency_ms)
        FILTER (WHERE latency_ms IS NOT NULL)                         AS p99
    FROM messages
    WHERE created_at >= now() - make_interval(mins => :minutes)
    """
)


async def window_stats(session: AsyncSession, minutes: int) -> dict[str, Any]:
    row = (await session.execute(_SQL, {"minutes": minutes})).mappings().one()
    inbound = int(row["inbound"] or 0)

    def ms(v: Any) -> int | None:
        return None if v is None else round(float(v))

    return {
        "window_minutes": minutes,
        "inbound_messages": inbound,
        "bot_replies": int(row["bot_replies"] or 0),
        "failed_sends": int(row["failed_sends"] or 0),
        "jobs_per_min": round(inbound / minutes, 2),
        "reply_latency_ms": {"p50": ms(row["p50"]), "p95": ms(row["p95"]), "p99": ms(row["p99"])},
    }


async def snapshot(session: AsyncSession) -> dict[str, Any]:
    totals = (
        (
            await session.execute(
                text(
                    """
                SELECT
                  (SELECT count(*) FROM conversations WHERE status = 'human') AS awaiting_human,
                  (SELECT count(*) FROM conversations)                       AS conversations,
                  (SELECT coalesce(sum(tokens_used), 0) FROM conversations)  AS llm_tokens,
                  (SELECT count(*) FROM appointments WHERE status = 'booked'
                     AND starts_at >= now())                                 AS upcoming_bookings
                """
                )
            )
        )
        .mappings()
        .one()
    )
    return {
        "last_5_min": await window_stats(session, 5),
        "last_hour": await window_stats(session, 60),
        "last_24h": await window_stats(session, 24 * 60),
        "totals": {k: int(v) for k, v in totals.items()},
    }
