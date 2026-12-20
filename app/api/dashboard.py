"""Owner dashboard (server-rendered Jinja2 + HTMX). Auth: JWT in an HttpOnly cookie."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin import service as admin
from app.admin.auth import (
    COOKIE_NAME,
    CurrentAdmin,
    SessionDep,
    authenticate,
    create_token,
    current_admin,
)
from app.api.admin_api import ingest_upload
from app.api.templating import templates
from app.config import get_settings
from app.db.models import Business

router = APIRouter(prefix="/admin", include_in_schema=False)
BASE = "/admin"


class LoginRequired(Exception):
    """Raised for dashboard pages without a valid cookie -> redirect to the login form."""


async def dashboard_admin(request: Request) -> CurrentAdmin:
    try:
        return await current_admin(request)
    except HTTPException as exc:
        raise LoginRequired() from exc


DashAdmin = Depends(dashboard_admin)


async def page_context(
    session: AsyncSession, business_id: int, *, base: str = BASE, readonly: bool = False
) -> dict[str, Any]:
    business = await session.get(Business, business_id)
    return {
        "base": base,
        "readonly": readonly,
        "business_name": business.name if business else None,
        "tz": business.timezone if business else "Africa/Cairo",
    }


@router.get("/login", response_class=HTMLResponse)
async def login_form(request: Request) -> Response:
    return templates.TemplateResponse(request, "admin/login.html", {})


@router.post("/login")
async def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    session: AsyncSession = SessionDep,
) -> Response:
    settings = get_settings()
    user = await authenticate(session, email, password)
    if user is None:
        return templates.TemplateResponse(
            request, "admin/login.html", {"error": "Wrong email or password."}, status_code=401
        )
    resp = RedirectResponse(BASE, status_code=303)
    resp.set_cookie(
        COOKIE_NAME,
        create_token(user, settings),
        max_age=settings.jwt_ttl_minutes * 60,
        httponly=True,  # not readable from JavaScript (XSS cannot steal it)
        secure=settings.app_env == "prod",
        samesite="strict",  # not sent on cross-site requests (CSRF)
        path="/admin",
    )
    return resp


@router.get("/logout")
async def logout() -> Response:
    resp = RedirectResponse(f"{BASE}/login", status_code=303)
    resp.delete_cookie(COOKIE_NAME, path="/admin")
    return resp


@router.get("", response_class=HTMLResponse)
async def inbox(
    request: Request,
    status: str | None = None,
    session: AsyncSession = SessionDep,
    me: CurrentAdmin = DashAdmin,
) -> Response:
    ctx = await page_context(session, me.business_id)
    rows = await admin.list_conversations(session, me.business_id, status=status or None)
    ctx.update(nav="inbox", status=status, conversations=rows)
    return templates.TemplateResponse(request, "admin/conversations.html", ctx)


@router.get("/partials/conversations", response_class=HTMLResponse)
async def inbox_partial(
    request: Request,
    status: str | None = None,
    session: AsyncSession = SessionDep,
    me: CurrentAdmin = DashAdmin,
) -> Response:
    ctx = await page_context(session, me.business_id)
    ctx["conversations"] = await admin.list_conversations(
        session, me.business_id, status=status or None
    )
    return templates.TemplateResponse(request, "admin/_conversation_list.html", ctx)


@router.get("/conversations/{conversation_id}", response_class=HTMLResponse)
async def conversation_page(
    request: Request,
    conversation_id: int,
    session: AsyncSession = SessionDep,
    me: CurrentAdmin = DashAdmin,
) -> Response:
    try:
        row = await admin.conversation_row(session, me.business_id, conversation_id)
    except admin.NotFound as exc:
        raise HTTPException(404, "conversation not found") from exc
    ctx = await page_context(session, me.business_id)
    ctx.update(nav="inbox", conv=row, messages=await admin.transcript(session, conversation_id))
    return templates.TemplateResponse(request, "admin/conversation.html", ctx)


async def _messages_partial(
    request: Request,
    session: AsyncSession,
    business_id: int,
    conversation_id: int,
    flash_error: str | None = None,
    *,
    base: str = BASE,
    readonly: bool = False,
) -> Response:
    try:
        await admin.get_conversation(session, business_id, conversation_id)
    except admin.NotFound as exc:
        raise HTTPException(404, "conversation not found") from exc
    ctx = await page_context(session, business_id, base=base, readonly=readonly)
    ctx.update(messages=await admin.transcript(session, conversation_id), flash_error=flash_error)
    return templates.TemplateResponse(request, "admin/_messages.html", ctx)


@router.get("/partials/conversations/{conversation_id}/messages", response_class=HTMLResponse)
async def messages_partial(
    request: Request,
    conversation_id: int,
    session: AsyncSession = SessionDep,
    me: CurrentAdmin = DashAdmin,
) -> Response:
    return await _messages_partial(request, session, me.business_id, conversation_id)


@router.post("/conversations/{conversation_id}/reply", response_class=HTMLResponse)
async def reply(
    request: Request,
    conversation_id: int,
    text: str = Form(...),
    session: AsyncSession = SessionDep,
    me: CurrentAdmin = DashAdmin,
) -> Response:
    error = None
    try:
        await admin.manual_reply(
            session, me.business_id, conversation_id, text, request.app.state.sender
        )
    except admin.NotFound as exc:
        raise HTTPException(404, "conversation not found") from exc
    except ValueError as exc:
        error = str(exc)
    return await _messages_partial(request, session, me.business_id, conversation_id, error)


@router.post("/conversations/{conversation_id}/status")
async def change_status(
    conversation_id: int,
    status: str = Form(...),
    session: AsyncSession = SessionDep,
    me: CurrentAdmin = DashAdmin,
) -> Response:
    try:
        await admin.set_status(session, me.business_id, conversation_id, status)
    except admin.NotFound as exc:
        raise HTTPException(404, "conversation not found") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return RedirectResponse(f"{BASE}/conversations/{conversation_id}", status_code=303)


@router.get("/appointments", response_class=HTMLResponse)
async def appointments(
    request: Request, session: AsyncSession = SessionDep, me: CurrentAdmin = DashAdmin
) -> Response:
    ctx = await page_context(session, me.business_id)
    ctx.update(
        nav="appointments", appointments=await admin.list_appointments(session, me.business_id)
    )
    return templates.TemplateResponse(request, "admin/appointments.html", ctx)


async def _kb_page(
    request: Request,
    session: AsyncSession,
    business_id: int,
    *,
    error: str | None = None,
    message: str | None = None,
    status_code: int = 200,
) -> Response:
    ctx = await page_context(session, business_id)
    ctx.update(
        nav="kb",
        documents=await admin.list_documents(session, business_id),
        error=error,
        message=message,
    )
    return templates.TemplateResponse(request, "admin/kb.html", ctx, status_code=status_code)


@router.get("/kb", response_class=HTMLResponse)
async def kb_page(
    request: Request, session: AsyncSession = SessionDep, me: CurrentAdmin = DashAdmin
) -> Response:
    return await _kb_page(request, session, me.business_id)


@router.post("/kb", response_class=HTMLResponse)
async def kb_upload(
    request: Request,
    file: UploadFile | None = File(default=None),
    url: str | None = Form(default=None),
    title: str | None = Form(default=None),
    session: AsyncSession = SessionDep,
    me: CurrentAdmin = DashAdmin,
) -> Response:
    try:
        result = await ingest_upload(request, session, me.business_id, file, url, title or None)
    except HTTPException as exc:
        await session.rollback()
        return await _kb_page(
            request, session, me.business_id, error=str(exc.detail), status_code=exc.status_code
        )
    verb = "Replaced" if result["replaced"] else "Indexed"
    return await _kb_page(
        request, session, me.business_id, message=f"{verb}: {result['chunks']} chunks."
    )


@router.post("/kb/{document_id}/delete")
async def kb_delete(
    document_id: int, session: AsyncSession = SessionDep, me: CurrentAdmin = DashAdmin
) -> Response:
    try:
        await admin.delete_document(session, me.business_id, document_id)
    except admin.NotFound as exc:
        raise HTTPException(404, "document not found") from exc
    return RedirectResponse(f"{BASE}/kb", status_code=303)
