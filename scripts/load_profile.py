"""Index data/knowledge.md for search (runs on every start; unchanged text costs nothing).

The short facts in data/profile.json are read directly by the api and the worker.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from sqlalchemy import delete

from app.config import get_settings
from app.db.models import KbDocument
from app.db.session import dispose_engine, get_sessionmaker
from app.llm.factory import build_llm
from app.profile import DATA_DIR, load_profile
from app.rag.ingest import ingest_text

SOURCE = "data/knowledge.md"


async def load(data_dir: Path = DATA_DIR) -> str:
    settings = get_settings()
    profile = load_profile(data_dir)
    text = (data_dir / "knowledge.md").read_text("utf-8")
    async with get_sessionmaker()() as session:
        await session.execute(delete(KbDocument).where(KbDocument.source != SOURCE))
        result = await ingest_text(
            session, build_llm(settings), settings, title=profile.name, source=SOURCE, text=text
        )
        await session.commit()
    return f"{profile.name}: {result.chunks} knowledge chunks, keywords {profile.keywords}"


async def main() -> int:
    try:
        print(await load())
    finally:
        await dispose_engine()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
