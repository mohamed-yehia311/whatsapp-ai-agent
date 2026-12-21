"""Local WhatsApp simulator: send a signed, Meta-shaped webhook and print the bot's reply.

    make simulate MSG="بكم تنظيف الأسنان؟"
    python -m scripts.simulate --text "hello" --from-number 201000000001

Replies to simulated messages are stored but never sent to real WhatsApp.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid

import httpx
from sqlalchemy import select

from app.config import get_settings, secret
from app.db.models import Message
from app.db.session import dispose_engine, get_sessionmaker
from app.demo import is_reset
from app.whatsapp.parser import build_text_payload
from app.whatsapp.signature import sign


async def wait_for_reply(wa_message_id: str, wait_s: float) -> list[Message]:
    sm = get_sessionmaker()
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        async with sm() as session:
            inbound = await session.scalar(
                select(Message).where(Message.wa_message_id == wa_message_id)
            )
            if inbound is not None:
                replies = (
                    await session.scalars(
                        select(Message)
                        .where(
                            Message.conversation_id == inbound.conversation_id,
                            Message.direction == "out",
                            Message.id > inbound.id,
                        )
                        .order_by(Message.id)
                    )
                ).all()
                if replies:
                    return list(replies)
        await asyncio.sleep(0.3)
    return []


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text", required=True)
    parser.add_argument("--from-number", default="201000000001")
    parser.add_argument("--name", default="عميل تجريبي")
    parser.add_argument("--url", default="http://localhost:8000/webhook")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args()

    settings = get_settings()
    wa_message_id = f"wamid.SIM.{uuid.uuid4().hex}"
    payload = build_text_payload(
        wa_message_id=wa_message_id,
        from_wa_id=args.from_number,
        text=args.text,
        phone_number_id=settings.whatsapp_phone_number_id or "SIMULATOR",
        profile_name=args.name,
        timestamp=int(time.time()),
    )
    body = json.dumps(payload, ensure_ascii=False).encode()
    headers = {"Content-Type": "application/json"}
    app_secret = secret(settings.whatsapp_app_secret)
    if app_secret:
        headers["X-Hub-Signature-256"] = sign(body, app_secret)

    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=10) as http:
        resp = await http.post(args.url, content=body, headers=headers)
    elapsed_ms = (time.perf_counter() - started) * 1000
    print(f"webhook -> {resp.status_code} {resp.text} ({elapsed_ms:.0f} ms)")
    if resp.status_code != 200:
        return 1

    print(f"> {args.text}")
    replies = await wait_for_reply(wa_message_id, 4 if is_reset(args.text) else args.timeout)
    await dispose_engine()
    if not replies:
        if is_reset(args.text):
            print("(demo /reset: this number's data was deleted; the confirmation is not stored)")
        else:
            print("(no reply: bot is silent for this conversation, or the worker is not running)")
        return 0
    for r in replies:
        print(f"< {r.body}")
        print(f"  [sender={r.sender} latency_ms={r.latency_ms} delivery={r.delivery_status}]")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
