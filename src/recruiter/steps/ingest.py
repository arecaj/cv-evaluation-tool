"""Schritt 1: Einlesen. Text aus PDF-Lebensläufen holen und normalisieren.

Es werden nur PDFs verarbeitet. Andere Dateien im CV-Ordner werden nicht still ignoriert,
sondern als `unsupported_format` gemeldet; versteckte Dateien (.DS_Store) werden übersprungen.
Fotos fallen automatisch weg, weil nur Text extrahiert wird.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from recruiter.models import RawDocument
from recruiter.textnorm import normalize

SUPPORTED_SUFFIX = ".pdf"
MIN_CHARS = 50


class IngestError(Exception):
    pass


@dataclass
class IngestFailure:
    candidate_id: str
    source_hash: str
    source_name: str
    reason: str


def candidate_id_for(data: bytes) -> str:
    """Stable, content-based ID: the same CV gets the same ID in every run."""
    return "K-" + hashlib.sha256(data).hexdigest()[:6]


def read_pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def load_document(path: Path) -> RawDocument:
    if path.suffix.lower() != SUPPORTED_SUFFIX:
        raise IngestError("unsupported_format")
    data = path.read_bytes()
    cid = candidate_id_for(data)
    try:
        text = normalize(read_pdf_text(path))
    except Exception as exc:  # defekte PDFs u. ä. sollen nur diesen Kandidaten treffen
        raise IngestError(f"unreadable: {type(exc).__name__}") from exc
    if len(text) < MIN_CHARS:
        raise IngestError("no_text")
    return RawDocument(
        candidate_id=cid,
        source_hash=hashlib.sha256(data).hexdigest()[:16],
        source_name=path.name,
        source_type="pdf",
        text=text,
    )


def load_dir(directory: Path) -> tuple[list[RawDocument], list[IngestFailure]]:
    docs: list[RawDocument] = []
    failures: list[IngestFailure] = []
    files = sorted(p for p in directory.iterdir() if p.is_file() and not p.name.startswith("."))
    for path in files:
        try:
            docs.append(load_document(path))
        except IngestError as exc:
            data = path.read_bytes()
            failures.append(
                IngestFailure(
                    candidate_id=candidate_id_for(data),
                    source_hash=hashlib.sha256(data).hexdigest()[:16],
                    source_name=path.name,
                    reason=str(exc),
                )
            )
    return docs, failures
