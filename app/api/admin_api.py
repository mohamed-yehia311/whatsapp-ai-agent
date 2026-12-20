"""JSON admin API (JWT). The HTMX dashboard uses the same service functions."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin import service as admin
from app.admin.auth import AdminDep, CurrentAdmin, SessionDep, authenticate, create_token
from app.config import get_settings
from app.rag.ingest import ingest_text
from app.rag.loaders import UnsupportedDocument, load_bytes, load_url

router = APIRouter(prefix="/admin/api", tags=["admin"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - not a secret


class MessageOut(BaseModel):
    id: int
    direction: str
    sender: str
    body: str
    created_at: datetime
    latency_ms: int | None
    delivery_status: str | None


class ConversationOut(BaseModel):
    id: int
    status: str
    customer_name: str | None
    customer_wa_id: str
    last_message_at: datetime
    last_message: str | None
    handoff_reason: str | None
    tokens_used: int
    simulated: bool


class TranscriptOut(BaseModel):
    conversation: ConversationOut
    messages: list[MessageOut]


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=4096)


class StatusIn(BaseModel):
    status: Literal["bot", "human", "closed"]


class AppointmentOut(BaseModel):
    id: int
    service: str
    customer_name: str | None
    customer_wa_id: str
    starts_at: datetime
    ends_at: datetime
    status: str


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))


@router.post("/login", response_model=TokenOut)
async def login(body: LoginIn, session: AsyncSession = SessionDep) -> TokenOut:
    user = await authenticate(session, body.email, body.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
    return TokenOut(access_token=create_token(user, get_settings()))


@router.get("/conversations", response_model=list[ConversationOut])
async def conversations(
    status_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
    session: AsyncSession = SessionDep,
    me: CurrentAdmin = AdminDep,
) -> list[Any]:
    rows = await admin.list_conversations(
        session, me.business_id, status=status_filter, limit=limit, offset=offset
    )
    return [ConversationOut(**r.__dict__) for r in rows]


async def _conversation_out(
    session: AsyncSession, me: CurrentAdmin, conversation_id: int
) -> ConversationOut:
    try:
        row = await admin.conversation_row(session, me.business_id, conversation_id)
    except admin.NotFound as exc:
        raise _not_found(exc) from exc
    return ConversationOut(**row.__dict__)


@router.get("/conversations/{conversation_id}", response_model=TranscriptOut)
async def conversation_detail(
    conversation_id: int, session: AsyncSession = SessionDep, me: CurrentAdmin = AdminDep
) -> TranscriptOut:
    conversation = await _conversation_out(session, me, conversation_id)
    msgs = await admin.transcript(session, conversation_id)
    return TranscriptOut(
        conversation=conversation,
        messages=[MessageOut.model_validate(m, from_attributes=True) for m in msgs],
    )


@router.post("/conversations/{conversation_id}/status", response_model=ConversationOut)
async def change_status(
    conversation_id: int,
    body: StatusIn,
    session: AsyncSession = SessionDep,
    me: CurrentAdmin = AdminDep,
) -> ConversationOut:
    try:
        await admin.set_status(session, me.business_id, conversation_id, body.status)
    except admin.NotFound as exc:
        raise _not_found(exc) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return await _conversation_out(session, me, conversation_id)


@router.post("/conversations/{conversation_id}/reply", response_model=MessageOut)
async def reply(
    conversation_id: int,
    body: ReplyIn,
    request: Request,
    session: AsyncSession = SessionDep,
    me: CurrentAdmin = AdminDep,
) -> MessageOut:
    try:
        msg = await admin.manual_reply(
            session, me.business_id, conversation_id, body.text, request.app.state.sender
        )
    except admin.NotFound as exc:
        raise _not_found(exc) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return MessageOut.model_validate(msg, from_attributes=True)


@router.get("/appointments", response_model=list[AppointmentOut])
async def appointments(
    upcoming: bool = True, session: AsyncSession = SessionDep, me: CurrentAdmin = AdminDep
) -> list[AppointmentOut]:
    rows = await admin.list_appointments(session, me.business_id, upcoming_only=upcoming)
    return [
        AppointmentOut(
            id=a.id,
            service=a.service.name,
            customer_name=a.customer.name,
            customer_wa_id=a.customer.wa_id,
            starts_at=a.starts_at,
            ends_at=a.ends_at,
            status=a.status,
        )
        for a in rows
    ]


@router.get("/kb")
async def kb_documents(
    session: AsyncSession = SessionDep, me: CurrentAdmin = AdminDep
) -> list[dict[str, Any]]:
    return [d.__dict__ for d in await admin.list_documents(session, me.business_id)]


async def ingest_upload(
    request: Request,
    session: AsyncSession,
    business_id: int,
    file: UploadFile | None,
    url: str | None,
    title: str | None,
) -> dict[str, Any]:
    try:
        if file is not None and file.filename:
            data = await file.read(MAX_UPLOAD_BYTES + 1)
            if len(data) > MAX_UPLOAD_BYTES:
                raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "file too large")
            text, source, default_title = (
                load_bytes(file.filename, data),
                file.filename,
                file.filename,
            )
        elif url:
            default_title, text = await load_url(url)
            source = url
        else:
            raise HTTPException(422, "send a file or a url")
        result = await ingest_text(
            session,
            request.app.state.llm,
            get_settings(),
            business_id=business_id,
            title=(title or default_title)[:300],
            source=source[:1000],
            text=text,
        )
    except (UnsupportedDocument, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    await session.commit()
    return {"document_id": result.document_id, "chunks": result.chunks, "replaced": result.replaced}


@router.post("/kb", status_code=status.HTTP_201_CREATED)
async def kb_upload(
    request: Request,
    file: UploadFile | None = File(default=None),
    url: str | None = Form(default=None),
    title: str | None = Form(default=None),
    session: AsyncSession = SessionDep,
    me: CurrentAdmin = AdminDep,
) -> dict[str, Any]:
    return await ingest_upload(request, session, me.business_id, file, url, title)


@router.delete("/kb/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def kb_delete(
    document_id: int, session: AsyncSession = SessionDep, me: CurrentAdmin = AdminDep
) -> None:
    try:
        await admin.delete_document(session, me.business_id, document_id)
    except admin.NotFound as exc:
        raise _not_found(exc) from exc
