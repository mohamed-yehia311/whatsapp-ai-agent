"""Turn PDF / DOCX / text / web pages into plain text. Arabic text is kept as-is (UTF-8)."""

from __future__ import annotations

import io
from pathlib import Path

import httpx
from bs4 import BeautifulSoup


class UnsupportedDocument(ValueError):
    pass


def load_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return "\n\n".join((page.extract_text() or "").strip() for page in reader.pages)


def load_docx(data: bytes) -> str:
    import docx

    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def load_text(data: bytes) -> str:
    return data.decode("utf-8-sig")


def html_to_text(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "svg", "form"]):
        tag.decompose()
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    if soup.head:
        soup.head.decompose()
    lines = [line.strip() for line in soup.get_text("\n").splitlines()]
    return title, "\n".join(line for line in lines if line)


async def load_url(url: str, http: httpx.AsyncClient | None = None) -> tuple[str, str]:
    """Fetch a page and return (title, text)."""
    if not url.startswith(("http://", "https://")):
        raise UnsupportedDocument("only http(s) URLs are supported")
    owns = http is None
    client = http or httpx.AsyncClient(timeout=20, follow_redirects=True)
    try:
        resp = await client.get(url, headers={"User-Agent": "whatsapp-ai-agent-kb-ingest/0.1"})
        resp.raise_for_status()
    finally:
        if owns:
            await client.aclose()
    content_type = resp.headers.get("content-type", "")
    if "pdf" in content_type:
        return url, load_pdf(resp.content)
    if "html" not in content_type and "text" in content_type:
        return url, resp.text
    title, text = html_to_text(resp.text)
    return title or url, text


def load_bytes(filename: str, data: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        return load_pdf(data)
    if suffix == ".docx":
        return load_docx(data)
    if suffix in {".txt", ".md", ".markdown", ".csv"}:
        return load_text(data)
    if suffix in {".html", ".htm"}:
        return html_to_text(load_text(data))[1]
    raise UnsupportedDocument(f"unsupported file type: {suffix or filename}")
