"""Jinja2 setup shared by the admin dashboard and the public demo view."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.templating import Jinja2Templates

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"

templates = Jinja2Templates(directory=TEMPLATES_DIR)


def localtime(value: datetime | None, tz: str = "Africa/Cairo", fmt: str = "%d %b %H:%M") -> str:
    if value is None:
        return ""
    return value.astimezone(ZoneInfo(tz)).strftime(fmt)


def mask(wa_id: str, hide: bool = False) -> str:
    """Phone numbers in the public demo view show only the last 3 digits."""
    if not hide:
        return f"+{wa_id}"
    return "•••••" + wa_id[-3:]


templates.env.filters["localtime"] = localtime
templates.env.filters["mask"] = mask
