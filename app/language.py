"""Which language to answer in."""

from __future__ import annotations

import re

from app.profile import Language

_ARABIC = re.compile(r"[\u0621-\u064A]")  # Arabic letters, not punctuation
_LATIN = re.compile(r"[A-Za-z]")


def detect_language(text: str | None) -> Language | None:
    """Very small heuristic: which script dominates the message."""
    if not text:
        return None
    arabic, latin = len(_ARABIC.findall(text)), len(_LATIN.findall(text))
    if arabic == latin == 0:
        return None
    return "Arabic" if arabic >= latin else "English"
