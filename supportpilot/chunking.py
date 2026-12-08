"""Document loading and chunking.

Chunking strategy: recursive splitting. Try to break on paragraph boundaries
first, then on sentences, then on words, so chunks stay semantically coherent.
Consecutive chunks overlap so that facts straddling a boundary are not lost.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

SUPPORTED = {".txt", ".md", ".pdf"}


@dataclass
class Chunk:
    id: str
    text: str
    source: str
    chunk_index: int
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def load_file(path: str | Path) -> str:
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    return path.read_text(encoding="utf-8", errors="ignore")


def iter_files(paths: list[str | Path]) -> list[Path]:
    files: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            files.extend(sorted(f for f in p.rglob("*") if f.suffix.lower() in SUPPORTED))
        elif p.suffix.lower() in SUPPORTED:
            files.append(p)
    return files


_SEPARATORS = ["\n\n", r"(?<=[.!?])\s+", " "]


def _split(text: str, size: int, level: int = 0) -> list[str]:
    """Recursively split text into pieces no longer than `size` characters."""
    if len(text) <= size:
        return [text]
    if level >= len(_SEPARATORS):
        return [text[i : i + size] for i in range(0, len(text), size)]
    pieces = [p for p in re.split(_SEPARATORS[level], text) if p.strip()]
    out: list[str] = []
    for p in pieces:
        out.extend(_split(p, size, level + 1) if len(p) > size else [p])
    return out


def chunk_text(text: str, size: int = 800, overlap: int = 120) -> list[str]:
    if overlap >= size:
        raise ValueError("overlap must be smaller than chunk size")
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    pieces = _split(text, size)

    chunks: list[str] = []
    current: list[str] = []
    for piece in pieces:
        if current and len("\n".join(current)) + 1 + len(piece) > size:
            # never end a chunk on a heading: carry trailing headings to the next chunk
            carry: list[str] = []
            while current and current[-1].lstrip().startswith("#"):
                carry.insert(0, current.pop())
            if current:
                chunks.append("\n".join(current))
                tail = chunks[-1][-overlap:] if overlap else ""
                tail = tail[tail.find(" ") + 1 :] if " " in tail else tail  # word boundary
                fits = len(tail) + len(piece) + sum(len(c) + 1 for c in carry) < size
                current = [tail] if tail and fits else []
            current += carry
        current.append(piece)
    if current:
        chunks.append("\n".join(current))
    return chunks


def chunk_document(text: str, source: str, size: int = 800, overlap: int = 120) -> list[Chunk]:
    title = next((line.lstrip("# ").strip() for line in text.splitlines() if line.strip()), source)
    chunks = []
    for i, piece in enumerate(chunk_text(text, size, overlap)):
        cid = hashlib.sha1(f"{source}:{i}:{piece[:50]}".encode()).hexdigest()[:12]
        chunks.append(Chunk(cid, piece, source, i, {"title": title[:120]}))
    return chunks
