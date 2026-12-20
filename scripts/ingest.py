"""Ingest knowledge-base documents (PDF, DOCX, TXT/MD, HTML files, or URLs).

make ingest SRC="data/demo/clinic_kb.md"            (inside the api container)
python -m scripts.ingest --business-id 1 file.pdf https://example.com/faq
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

from app.config import get_settings
from app.db.models import Business
from app.db.session import dispose_engine, get_sessionmaker
from app.llm.factory import build_llm
from app.rag.ingest import ingest_text
from app.rag.loaders import load_bytes, load_url


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", help="file paths or http(s) URLs")
    parser.add_argument("--business-id", type=int, help="default: the oldest business")
    parser.add_argument("--title", help="document title (default: file name / page title)")
    args = parser.parse_args()

    settings = get_settings()
    llm = build_llm(settings)
    async with get_sessionmaker()() as session:
        if args.business_id:
            business = await session.get(Business, args.business_id)
        else:
            business = await session.scalar(select(Business).order_by(Business.id).limit(1))
        if business is None:
            print("No business found: run `make seed-demo` or send a message first.")
            return 1
        for src in args.sources:
            if src.startswith(("http://", "https://")):
                title, text = await load_url(src)
            else:
                path = Path(src)
                data = await asyncio.to_thread(path.read_bytes)
                title, text = path.stem, load_bytes(path.name, data)
            result = await ingest_text(
                session,
                llm,
                settings,
                business_id=business.id,
                title=args.title or title,
                source=src,
                text=text,
            )
            await session.commit()
            verb = "replaced" if result.replaced else "added"
            print(f"{verb}: {src} -> {result.chunks} chunks (document {result.document_id})")
    await dispose_engine()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
