"""Read-only, unauthenticated view of the demo business (/demo/admin), DEMO_MODE only.

Shows the dashboard side of the demo to visitors. Phone numbers are masked; there are no
actions (no replies, no status changes, no KB). All data is fictional and deleted after 24 h.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin import service as admin
from app.admin.auth import SessionDep
from app.api.dashboard import _messages_partial, page_context
from app.api.templating import templates
from app.config import get_settings
from app.db.models import Business

router = APIRouter(prefix="/demo/admin", include_in_schema=False)
BASE = "/demo/admin"


async def _demo_business_id(session: AsyncSession) -> int:
    settings = get_settings()
    if not settings.demo_mode:
        raise HTTPException(404, "not found")
    business_id = None
    if settings.whatsapp_phone_number_id:
        business_id = await session.scalar(
            select(Business.id).where(
                Business.wa_phone_number_id == settings.whatsapp_phone_number_id
            )
        )
    business_id = business_id or await session.scalar(
        select(Business.id).order_by(Business.id).limit(1)
    )
    if business_id is None:
        raise HTTPException(404, "demo not seeded")
    return int(business_id)


async def _ctx(session: AsyncSession, business_id: int) -> dict[str, object]:
    return await page_context(session, business_id, base=BASE, readonly=True)


@router.get("", response_class=HTMLResponse)
async def inbox(
    request: Request, status: str | None = None, session: AsyncSession = SessionDep
) -> Response:
    bid = await _demo_business_id(session)
    ctx = await _ctx(session, bid)
    ctx.update(
        nav="inbox",
        status=status,
        conversations=await admin.list_conversations(session, bid, status=status or None),
    )
    return templates.TemplateResponse(request, "admin/conversations.html", ctx)


@router.get("/partials/conversations", response_class=HTMLResponse)
async def inbox_partial(
    request: Request, status: str | None = None, session: AsyncSession = SessionDep
) -> Response:
    bid = await _demo_business_id(session)
    ctx = await _ctx(session, bid)
    ctx["conversations"] = await admin.list_conversations(session, bid, status=status or None)
    return templates.TemplateResponse(request, "admin/_conversation_list.html", ctx)


@router.get("/conversations/{conversation_id}", response_class=HTMLResponse)
async def conversation(
    request: Request, conversation_id: int, session: AsyncSession = SessionDep
) -> Response:
    bid = await _demo_business_id(session)
    try:
        row = await admin.conversation_row(session, bid, conversation_id)
    except admin.NotFound as exc:
        raise HTTPException(404, "conversation not found") from exc
    ctx = await _ctx(session, bid)
    ctx.update(nav="inbox", conv=row, messages=await admin.transcript(session, conversation_id))
    return templates.TemplateResponse(request, "admin/conversation.html", ctx)


@router.get("/partials/conversations/{conversation_id}/messages", response_class=HTMLResponse)
async def messages(
    request: Request, conversation_id: int, session: AsyncSession = SessionDep
) -> Response:
    bid = await _demo_business_id(session)
    return await _messages_partial(request, session, bid, conversation_id, base=BASE, readonly=True)


@router.get("/appointments", response_class=HTMLResponse)
async def appointments(request: Request, session: AsyncSession = SessionDep) -> Response:
    bid = await _demo_business_id(session)
    ctx = await _ctx(session, bid)
    ctx.update(nav="appointments", appointments=await admin.list_appointments(session, bid))
    return templates.TemplateResponse(request, "admin/appointments.html", ctx)
