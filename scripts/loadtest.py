"""Load test: signed webhook POSTs -> queue -> worker -> stored replies.

    make loadtest N=1000 C=50

Measures (1) the webhook: requests/s and latency percentiles, and (2) the whole pipeline:
jobs/min until every message has a stored reply, plus reply latency percentiles (receipt ->
reply stored, includes queue wait). Messages are marked `simulated` (replies are never
sent to WhatsApp) and unique sender numbers (per-customer rate limits do not interfere). Run the
worker with LLM_PROVIDER=fake (docker-compose.loadtest.yml) to measure *our* system, not
the LLM provider's latency or free-tier quota.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import statistics
import sys
import time
from typing import Any

import httpx
from sqlalchemy import delete, func, select

from app.config import get_settings, secret
from app.db.models import Customer, Message
from app.db.session import dispose_engine, get_sessionmaker
from app.whatsapp.parser import build_text_event
from app.whatsapp.signature import SIGNATURE_HEADER, sign

# Each has the keyword, so the chat gate lets it in.
QUESTIONS = [
    "portfolio: what have you built?",
    "بورتفوليو: ايه مشاريعك؟",
    "portfolio: do you know Docker?",
]


def pct(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1))))
    return ordered[k]


async def fire(args: argparse.Namespace, run_id: str) -> dict[str, Any]:
    settings = get_settings()
    hmac_key = secret(settings.waha_hmac_key)
    sem = asyncio.Semaphore(args.concurrency)
    latencies: list[float] = []
    errors = 0

    async def one(i: int, http: httpx.AsyncClient) -> None:
        nonlocal errors
        payload = build_text_event(
            wa_message_id=f"LOAD.{run_id}.{i}",
            from_wa_id=f"999{run_id[:4]}{i:06d}",
            text=QUESTIONS[i % len(QUESTIONS)],
            session=settings.waha_session,
            profile_name="load test",
            timestamp=int(time.time()),
            simulated=True,
        )
        body = json.dumps(payload, ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json"}
        if hmac_key:
            headers[SIGNATURE_HEADER] = sign(body, hmac_key)
        async with sem:
            t = time.perf_counter()
            try:
                resp = await http.post(args.url, content=body, headers=headers)
                ok = resp.status_code == 200
            except httpx.HTTPError:
                ok = False
            latencies.append((time.perf_counter() - t) * 1000)
            errors += 0 if ok else 1

    limits = httpx.Limits(max_connections=args.concurrency)
    async with httpx.AsyncClient(timeout=30, limits=limits) as http:
        started = time.perf_counter()
        await asyncio.gather(*(one(i, http) for i in range(args.messages)))
        elapsed = time.perf_counter() - started
    return {
        "requests": args.messages,
        "concurrency": args.concurrency,
        "errors": errors,
        "duration_s": round(elapsed, 2),
        "requests_per_s": round(args.messages / elapsed, 1),
        "latency_ms": {
            "p50": round(pct(latencies, 50), 1),
            "p95": round(pct(latencies, 95), 1),
            "p99": round(pct(latencies, 99), 1),
            "mean": round(statistics.fmean(latencies), 1),
        },
    }


async def wait_for_replies(args: argparse.Namespace, run_id: str) -> dict[str, Any]:
    sm = get_sessionmaker()
    prefix = f"LOAD.{run_id}.%"
    deadline = time.monotonic() + args.wait_timeout
    inbound_convs = select(Message.conversation_id).where(Message.wa_message_id.like(prefix))
    replies_q = select(Message).where(
        Message.direction == "out", Message.conversation_id.in_(inbound_convs)
    )
    while True:
        async with sm() as session:
            done = await session.scalar(select(func.count()).select_from(replies_q.subquery()))
        if (done or 0) >= args.messages or time.monotonic() > deadline:
            break
        await asyncio.sleep(0.5)
    async with sm() as session:
        replies = list((await session.scalars(replies_q)).all())
        first_in = await session.scalar(
            select(func.min(Message.created_at)).where(Message.wa_message_id.like(prefix))
        )
    lat = [float(m.latency_ms) for m in replies if m.latency_ms is not None]
    last_out = max((m.created_at for m in replies), default=None)
    span = (last_out - first_in).total_seconds() if last_out and first_in else float("nan")
    return {
        "replied": len(replies),
        "expected": args.messages,
        "pipeline_duration_s": round(span, 2),
        "jobs_per_min": round(len(replies) / span * 60) if span and span > 0 else None,
        "reply_latency_ms": {
            "p50": round(pct(lat, 50)),
            "p95": round(pct(lat, 95)),
            "p99": round(pct(lat, 99)),
        },
    }


async def cleanup(run_id: str) -> None:
    async with get_sessionmaker()() as session:
        await session.execute(delete(Customer).where(Customer.wa_id.like(f"999{run_id[:4]}%")))
        await session.commit()


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--messages", "-n", type=int, default=500)
    parser.add_argument("--concurrency", "-c", type=int, default=50)
    parser.add_argument("--url", default="http://localhost:8000/webhook")
    parser.add_argument("--wait-timeout", type=float, default=300)
    parser.add_argument("--keep", action="store_true", help="keep the generated conversations")
    parser.add_argument("--json-out")
    args = parser.parse_args()

    run_id = f"{secrets.randbelow(10**8):08d}"  # digits: it is part of the fake phone numbers
    print(f"run {run_id}: {args.messages} messages, concurrency {args.concurrency}")
    webhook = await fire(args, run_id)
    print("webhook:", json.dumps(webhook))
    pipeline = await wait_for_replies(args, run_id)
    print("pipeline:", json.dumps(pipeline))
    if not args.keep:
        await cleanup(run_id)
    if args.json_out:
        with open(args.json_out, "w") as f:  # noqa: ASYNC230 - tiny file at exit
            json.dump({"webhook": webhook, "pipeline": pipeline}, f, indent=2)
    await dispose_engine()
    return 0 if webhook["errors"] == 0 and pipeline["replied"] >= args.messages else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
