from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.auth import AdminDep, CurrentAdmin, SessionDep
from app.services.metrics import snapshot

router = APIRouter(tags=["metrics"])


@router.get("/admin/api/metrics")
async def metrics(
    session: AsyncSession = SessionDep, me: CurrentAdmin = AdminDep
) -> dict[str, Any]:
    """Reply latency percentiles, jobs/min, failures, handoffs. Admin only."""
    return await snapshot(session)
