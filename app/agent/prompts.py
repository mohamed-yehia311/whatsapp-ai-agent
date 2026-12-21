"""System prompt. Kept short on purpose: free-tier token limits, and lower latency."""

from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.db.models import Business

_ARABIC = re.compile(r"[\u0621-\u064A]")  # Arabic letters, not punctuation
_LATIN = re.compile(r"[A-Za-z]")


def detect_language(text: str | None) -> str | None:
    """Very small heuristic: which script dominates the customer's message."""
    if not text:
        return None
    arabic, latin = len(_ARABIC.findall(text)), len(_LATIN.findall(text))
    if arabic == latin == 0:
        return None
    return "Arabic" if arabic >= latin else "English"


def build_system_prompt(
    business: Business,
    tool_names: set[str],
    extra_context: str = "",
    now: datetime | None = None,
    customer_language: str | None = None,
) -> str:
    tz = ZoneInfo(business.timezone)
    now = (now or datetime.now(tz)).astimezone(tz)
    lines = [
        f'You are the WhatsApp customer-service assistant of "{business.name}".',
        f"Now: {now:%A %Y-%m-%d %H:%M} ({business.timezone}).",
        "Always reply in the language and register of the customer's LATEST message "
        "(Egyptian dialect -> Egyptian dialect, MSA -> MSA, English -> English), even after "
        "tool calls. Keep replies short, friendly, WhatsApp style, "
        "no markdown headings.",
    ]
    if "search_kb" in tool_names:
        lines.append(
            "For any question about the business (services, prices, hours, location, policies) "
            "call search_kb first and answer ONLY from its results. Never invent prices, times "
            "or policies. If the results do not mention it, say you don't have that information "
            "(never claim the business does not offer it) and offer to connect a staff member."
        )
    if "list_available_slots" in tool_names:
        lines.append(
            "Bookings: use list_available_slots before suggesting times; book only after the "
            "customer confirms the service and exact time; use list_my_appointments to find an "
            "appointment to cancel or reschedule (reschedule = book new, then cancel old). "
            "Dates are YYYY-MM-DD, times are local."
        )
    if "handoff_to_human" in tool_names:
        lines.append(
            "Call handoff_to_human when the customer asks for a person, complains, is upset, "
            "or you cannot help after searching."
        )
    if customer_language:
        lines.append(
            f"The customer's latest message is in {customer_language}: reply in "
            f"{customer_language}."
        )
    if extra_context:
        lines.append(extra_context)
    return "\n".join(lines)
