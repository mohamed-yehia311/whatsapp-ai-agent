"""Who the bot speaks for: data/profile.json (short facts) next to data/knowledge.md (details)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
Language = Literal["Arabic", "English"]


class Profile(BaseModel):
    name: str
    timezone: str = "Africa/Cairo"
    # If set, the bot stays silent in a chat until a message contains one. Empty: answer all.
    keywords: list[str] = []
    # Always in the prompt, so the main facts never depend on a search.
    about: list[str]
    # Optional text sent before the first answer of a chat, per language.
    intro: dict[Language, str] = {}


def load_profile(data_dir: Path = DATA_DIR) -> Profile:
    return Profile.model_validate_json((data_dir / "profile.json").read_text("utf-8"))
