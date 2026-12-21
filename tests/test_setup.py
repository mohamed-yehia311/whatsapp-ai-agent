import json
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Business, KbChunk, Service
from scripts.setup_business import DATA, setup
from scripts.whatsapp_login import LoginError, WahaSession, login


async def test_setup_business_is_idempotent_and_reuses_the_existing_business(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    session.add(Business(name="old", wa_session="other-number", settings={"extra": 1}))
    await session.commit()
    monkeypatch.setattr(get_settings(), "owner_whatsapp_number", "+20 100")
    first = await setup()
    assert await setup() == first
    session.expire_all()
    [biz] = (await session.scalars(select(Business))).all()
    assert biz.wa_session == get_settings().waha_session
    assert biz.settings["opening_hours"]["fri"] == []
    assert biz.settings["extra"] == 1 and biz.settings["owner_wa_id"] == "20100"
    assert await session.scalar(select(func.count()).select_from(Service)) == 6
    assert (await session.scalar(select(func.count()).select_from(KbChunk)) or 0) > 3


async def test_services_removed_from_the_file_are_deactivated(
    session: AsyncSession, tmp_path: Path
) -> None:
    await setup()
    config = json.loads((DATA / "business.json").read_text())
    config["services"] = config["services"][:1]
    (tmp_path / "business.json").write_text(json.dumps(config))
    (tmp_path / "knowledge.md").write_text("# معلومات\nمحل ورد.")
    await setup(tmp_path)
    active = (await session.scalars(select(Service.name).where(Service.active))).all()
    assert active == [config["services"][0]["name"]]


def _waha(statuses: list[str], calls: list[str]) -> httpx.AsyncClient:
    """Fake WAHA that walks through `statuses`, one per status request."""

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        if request.url.path.endswith("/auth/qr"):
            return httpx.Response(200, json={"value": "2@qr-data"})
        if request.method == "POST":
            return httpx.Response(201, json={})
        status = statuses.pop(0) if len(statuses) > 1 else statuses[0]
        if status == "BOOTING":
            raise httpx.ConnectError("refused")
        if status == "MISSING":
            return httpx.Response(404, json={"message": "not found"})
        if status == "BAD_KEY":
            return httpx.Response(401)
        return httpx.Response(200, json={"status": status, "me": {"id": "201000000009@c.us"}})

    return httpx.AsyncClient(base_url="http://waha", transport=httpx.MockTransport(handle))


async def test_login_creates_the_session_shows_the_qr_and_waits(
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[str] = []
    steps = ["BOOTING", "MISSING", "STARTING", "SCAN_QR_CODE", "SCAN_QR_CODE", "WORKING"]
    number = await login(WahaSession(_waha(steps, calls), "default"), 5, poll_s=0)
    assert number == "201000000009"
    assert calls.count("POST /api/sessions") == 1
    assert capsys.readouterr().out.count("Linked devices") == 1  # same code printed once


async def test_login_restarts_a_failed_session() -> None:
    calls: list[str] = []
    await login(WahaSession(_waha(["FAILED", "STOPPED", "WORKING"], calls), "default"), 5, poll_s=0)
    assert "POST /api/sessions/default/restart" in calls
    assert "POST /api/sessions/default/start" in calls


async def test_login_reports_a_wrong_key_and_a_timeout() -> None:
    with pytest.raises(LoginError, match="API key"):
        await login(WahaSession(_waha(["BAD_KEY"], []), "default"), 5, poll_s=0)
    with pytest.raises(LoginError, match="timed out"):
        await login(WahaSession(_waha(["STARTING"], []), "default"), 0.05, poll_s=0.01)
