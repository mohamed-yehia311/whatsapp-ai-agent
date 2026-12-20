from datetime import UTC, datetime, timedelta
from decimal import Decimal

import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.auth import hash_password
from app.db.models import (
    AdminUser,
    Appointment,
    Business,
    Conversation,
    Customer,
    Message,
    Service,
)
from app.whatsapp.client import FakeWhatsAppClient
from scripts.create_admin import create_admin

PASSWORD = "correct horse battery"


async def _world(session: AsyncSession) -> dict[str, int]:
    a = Business(name="عيادة الابتسامة", wa_phone_number_id="A", settings={})
    b = Business(name="Other", wa_phone_number_id="B", settings={})
    session.add_all([a, b])
    await session.flush()
    session.add(
        AdminUser(business_id=a.id, email="owner@a.test", password_hash=hash_password(PASSWORD))
    )
    real = Customer(business_id=a.id, wa_id="201111", name="منى")
    sim = Customer(business_id=a.id, wa_id="201222", name="Sim", simulated=True)
    other = Customer(business_id=b.id, wa_id="203333", name="Else")
    session.add_all([real, sim, other])
    await session.flush()
    c1 = Conversation(business_id=a.id, customer_id=real.id, status="human", handoff_reason="شكوى")
    c2 = Conversation(business_id=a.id, customer_id=sim.id, status="bot")
    c3 = Conversation(business_id=b.id, customer_id=other.id, status="bot")
    session.add_all([c1, c2, c3])
    await session.flush()
    session.add_all(
        [
            Message(conversation_id=c1.id, direction="in", sender="customer", body="عايز أكلم حد"),
            Message(
                conversation_id=c1.id, direction="out", sender="bot", body="حاضر", latency_ms=900
            ),
            Message(conversation_id=c2.id, direction="in", sender="customer", body="hello"),
        ]
    )
    svc = Service(business_id=a.id, name="كشف", duration_min=30, price=Decimal(200))
    session.add(svc)
    await session.flush()
    start = datetime.now(UTC) + timedelta(days=2)
    session.add(
        Appointment(
            business_id=a.id,
            customer_id=real.id,
            service_id=svc.id,
            starts_at=start,
            ends_at=start + timedelta(minutes=30),
        )
    )
    await session.commit()
    return {"real": c1.id, "sim": c2.id, "other": c3.id}


async def _token(client: AsyncClient) -> dict[str, str]:
    resp = await client.post(
        "/admin/api/login", json={"email": "owner@a.test", "password": PASSWORD}
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def test_login_and_token_checks(client: AsyncClient, session: AsyncSession) -> None:
    await _world(session)
    bad = await client.post("/admin/api/login", json={"email": "owner@a.test", "password": "x"})
    assert bad.status_code == 401
    unknown = await client.post("/admin/api/login", json={"email": "no@a.test", "password": "x"})
    assert unknown.status_code == 401
    assert (await client.get("/admin/api/conversations")).status_code == 401
    garbage = {"Authorization": "Bearer not.a.jwt"}
    assert (await client.get("/admin/api/conversations", headers=garbage)).status_code == 401
    expired = jwt.encode(
        {"sub": "1", "biz": 1, "exp": datetime.now(UTC) - timedelta(minutes=1)},
        "test-jwt-secret-with-enough-length-0123456789",
        algorithm="HS256",
    )
    resp = await client.get(
        "/admin/api/conversations", headers={"Authorization": f"Bearer {expired}"}
    )
    assert resp.status_code == 401
    forged = jwt.encode(
        {"sub": "1", "biz": 1, "exp": datetime.now(UTC) + timedelta(hours=1)},
        "wrong-secret-wrong-secret-wrong-secret!",
        algorithm="HS256",
    )
    resp = await client.get(
        "/admin/api/conversations", headers={"Authorization": f"Bearer {forged}"}
    )
    assert resp.status_code == 401


async def test_conversations_are_scoped_to_the_admins_business(
    client: AsyncClient, session: AsyncSession
) -> None:
    ids = await _world(session)
    h = await _token(client)
    rows = (await client.get("/admin/api/conversations", headers=h)).json()
    assert {r["id"] for r in rows} == {ids["real"], ids["sim"]}
    human = (await client.get("/admin/api/conversations?status_filter=human", headers=h)).json()
    assert [r["id"] for r in human] == [ids["real"]]
    assert human[0]["last_message"] == "حاضر" and human[0]["handoff_reason"] == "شكوى"
    assert (
        await client.get(f"/admin/api/conversations/{ids['other']}", headers=h)
    ).status_code == 404

    detail = (await client.get(f"/admin/api/conversations/{ids['real']}", headers=h)).json()
    assert [m["body"] for m in detail["messages"]] == ["عايز أكلم حد", "حاضر"]
    assert detail["messages"][1]["latency_ms"] == 900


async def test_status_changes(client: AsyncClient, session: AsyncSession) -> None:
    ids = await _world(session)
    h = await _token(client)
    url = f"/admin/api/conversations/{ids['real']}/status"
    resp = await client.post(url, json={"status": "bot"}, headers=h)
    assert resp.json()["status"] == "bot" and resp.json()["handoff_reason"] is None
    assert (await client.post(url, json={"status": "human"}, headers=h)).json()["status"] == "human"
    assert (await client.post(url, json={"status": "closed"}, headers=h)).status_code == 200
    assert (await client.post(url, json={"status": "bot"}, headers=h)).status_code == 409
    assert (await client.post(url, json={"status": "nope"}, headers=h)).status_code == 422


async def test_manual_reply_sends_pauses_bot_and_respects_simulator(
    client: AsyncClient, session: AsyncSession, fake_sender: FakeWhatsAppClient
) -> None:
    ids = await _world(session)
    h = await _token(client)
    resp = await client.post(
        f"/admin/api/conversations/{ids['real']}/reply",
        json={"text": "أهلاً، معاك د. منى"},
        headers=h,
    )
    assert resp.status_code == 200
    assert resp.json()["sender"] == "human" and resp.json()["delivery_status"] == "sent"
    assert fake_sender.sent == [("201111", "أهلاً، معاك د. منى")]

    resp = await client.post(
        f"/admin/api/conversations/{ids['sim']}/reply", json={"text": "hi"}, headers=h
    )
    assert resp.json()["delivery_status"] == "simulated"
    assert len(fake_sender.sent) == 1  # simulator customers never get real messages
    conv = await session.scalar(
        select(Conversation)
        .where(Conversation.id == ids["sim"])
        .execution_options(populate_existing=True)
    )
    assert conv is not None and conv.status == "human"  # staff reply pauses the bot


async def test_appointments_and_kb(client: AsyncClient, session: AsyncSession) -> None:
    await _world(session)
    h = await _token(client)
    [appt] = (await client.get("/admin/api/appointments", headers=h)).json()
    assert appt["service"] == "كشف" and appt["customer_wa_id"] == "201111"

    files = {"file": ("faq.md", "# الأسعار\nالكشف 200 جنيه".encode(), "text/markdown")}
    resp = await client.post("/admin/api/kb", files=files, headers=h)
    assert resp.status_code == 201 and resp.json()["chunks"] == 1
    [doc] = (await client.get("/admin/api/kb", headers=h)).json()
    assert doc["title"] == "faq.md" and doc["chunks"] == 1
    bad = {"file": ("x.exe", b"MZ", "application/octet-stream")}
    assert (await client.post("/admin/api/kb", files=bad, headers=h)).status_code == 422
    assert (await client.delete(f"/admin/api/kb/{doc['id']}", headers=h)).status_code == 204
    assert (await client.delete(f"/admin/api/kb/{doc['id']}", headers=h)).status_code == 404


async def test_dashboard_login_flow_and_pages(client: AsyncClient, session: AsyncSession) -> None:
    ids = await _world(session)
    resp = await client.get("/admin")
    assert resp.status_code == 303 and resp.headers["location"] == "/admin/login"
    assert "Owner dashboard" in (await client.get("/admin/login")).text
    bad = await client.post("/admin/login", data={"email": "owner@a.test", "password": "no"})
    assert bad.status_code == 401
    ok = await client.post("/admin/login", data={"email": "owner@a.test", "password": PASSWORD})
    assert ok.status_code == 303
    cookie = ok.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie

    inbox = await client.get("/admin")
    assert inbox.status_code == 200 and "منى" in inbox.text and "Else" not in inbox.text
    assert "عايز أكلم حد" in (await client.get(f"/admin/conversations/{ids['real']}")).text
    partial = await client.get(f"/admin/partials/conversations/{ids['real']}/messages")
    assert "حاضر" in partial.text and "<html" not in partial.text
    reply = await client.post(f"/admin/conversations/{ids['real']}/reply", data={"text": "تمام"})
    assert "تمام" in reply.text
    status = await client.post(f"/admin/conversations/{ids['real']}/status", data={"status": "bot"})
    assert status.status_code == 303
    assert "كشف" in (await client.get("/admin/appointments")).text
    kb = await client.post("/admin/kb", files={"file": ("a.txt", "نص".encode(), "text/plain")})
    assert "Indexed: 1 chunks" in kb.text
    assert (await client.get("/static/htmx.min.js")).status_code == 200
    out = await client.get("/admin/logout")
    assert out.status_code == 303


async def test_create_admin_script(session: AsyncSession) -> None:
    session.add(Business(name="B", wa_phone_number_id="x", settings={}))
    await session.commit()
    assert "created" in await create_admin("Boss@X.test", "long-password-1", None)
    assert "updated" in await create_admin("boss@x.test", "long-password-2", None)
    with pytest.raises(ValueError):
        await create_admin("a@b.c", "short", None)
