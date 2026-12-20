"""Split text into overlapping chunks that respect headings, paragraphs and sentences.

Chunks are sized in characters (~600 with ~100 overlap): close enough to tokens for
retrieval, and works the same for Arabic and English without a tokenizer. Markdown-style
headings (`# Prices`) start a new section, and the heading is repeated at the top of every
chunk of that section so a chunk like "cleaning: 400" still says it is about prices.
"""

from __future__ import annotations

import re

_SENTENCE_END = re.compile(r"(?<=[.!?؟۔…])\s+|\n")


def _pieces(text: str, max_chars: int) -> list[str]:
    """Paragraphs, then sentences for long paragraphs, then hard splits for huge sentences."""
    out: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            out.append(para)
            continue
        for sentence in _SENTENCE_END.split(para):
            sentence = sentence.strip()
            while len(sentence) > max_chars:
                cut = sentence.rfind(" ", 0, max_chars)
                cut = cut if cut > max_chars // 2 else max_chars
                out.append(sentence[:cut].strip())
                sentence = sentence[cut:].strip()
            if sentence:
                out.append(sentence)
    return out


def _chunk_plain(text: str, max_chars: int, overlap: int) -> list[str]:
    chunks: list[str] = []
    current = ""
    for piece in _pieces(text, max_chars):
        candidate = f"{current}\n{piece}" if current else piece
        if len(candidate) <= max_chars:
            current = candidate
            continue
        chunks.append(current)
        # Carry the tail of the previous chunk so facts split across a boundary survive.
        tail = current[-overlap:] if overlap else ""
        tail = tail[tail.find(" ") + 1 :] if " " in tail else tail
        current = f"{tail}\n{piece}" if tail and len(tail) + len(piece) < max_chars else piece
    if current:
        chunks.append(current)
    return chunks


def _sections(text: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    heading = ""
    body: list[str] = []
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            if "".join(body).strip():
                sections.append((heading, "\n".join(body)))
            heading, body = line.strip().lstrip("#").strip(), []
        else:
            body.append(line)
    if "".join(body).strip():
        sections.append((heading, "\n".join(body)))
    return sections


def chunk_text(text: str, max_chars: int = 600, overlap: int = 100) -> list[str]:
    chunks: list[str] = []
    for heading, body in _sections(text):
        budget = max(100, max_chars - len(heading) - 1) if heading else max_chars
        for piece in _chunk_plain(body, budget, overlap):
            chunks.append(f"{heading}\n{piece}" if heading else piece)
    return chunks
