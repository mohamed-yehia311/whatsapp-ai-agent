"""Jinja2 setup for the admin dashboard."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.templating import Jinja2Templates

from app.whatsapp.parser import display_id

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"

templates = Jinja2Templates(directory=TEMPLATES_DIR)


def localtime(value: datetime | None, tz: str = "Africa/Cairo", fmt: str = "%d %b %H:%M") -> str:
    if value is None:
        return ""
    return value.astimezone(ZoneInfo(tz)).strftime(fmt)


templates.env.filters["localtime"] = localtime
templates.env.filters["contact"] = display_id
