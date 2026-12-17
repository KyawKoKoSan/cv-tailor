"""CV file checks and plain-text extraction. No model calls."""

from __future__ import annotations

import json
import os
import re
import uuid
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from docx import Document

from app.profile.errors import IntakeError
from app.profile.pdf_text import extract_pdf_text

MAX_BYTES = 15 * 1024 * 1024
MAX_TEXT_CHARS = 20_000


@dataclass(frozen=True)
class IntakeResult:
    profile_id: str
    pages: int | None
    text: str


@dataclass(frozen=True)
class StoredProfileSource:
    profile_id: str
    kind: str
    pages: int | None
    text: str
    data: bytes


def upload_root() -> Path:
    raw = os.environ.get("UPLOAD_DIR", "data/uploads")
    return Path(raw)


def intake_cv(data: bytes) -> IntakeResult:
    """Validate a CV from its bytes, store it under a new id, and return its text."""
    if not data:
        raise IntakeError(400, "The file is empty.")
    if len(data) > MAX_BYTES:
        raise IntakeError(413, "File is larger than 15 MB.")

    kind = _detect_kind(data)
    if kind == "pdf":
        pages, text = extract_pdf_text(data)
        suffix = ".pdf"
    else:
        pages, text = _extract_docx(data)
        suffix = ".docx"
    text = _cap_text(text)

    profile_id = uuid.uuid4().hex
    _store(profile_id, suffix, data, text, pages)
    return IntakeResult(profile_id=profile_id, pages=pages, text=text)


def load_profile_source(profile_id: str) -> StoredProfileSource:
    """Load an uploaded source using its generated profile id."""
    if re.fullmatch(r"[a-f0-9]{32}", profile_id) is None:
        raise IntakeError(404, "Profile not found.")

    folder = upload_root() / profile_id
    meta_path = folder / "meta.json"
    text_path = folder / "text.txt"
    if not folder.is_dir() or not meta_path.is_file() or not text_path.is_file():
        raise IntakeError(404, "Profile not found.")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    kind = meta.get("kind")
    if kind not in {"pdf", "docx"}:
        raise RuntimeError("Stored profile has an unsupported source type.")

    source_path = folder / f"source.{kind}"
    if not source_path.is_file():
        raise RuntimeError("Stored profile source file is missing.")

    pages = meta.get("pages")
    if pages is not None and not isinstance(pages, int):
        raise RuntimeError("Stored profile has invalid page metadata.")

    return StoredProfileSource(
        profile_id=profile_id,
        kind=kind,
        pages=pages,
        text=text_path.read_text(encoding="utf-8"),
        data=source_path.read_bytes(),
    )


def _detect_kind(data: bytes) -> str:
    if data.lstrip().startswith(b"%PDF"):
        return "pdf"
    if _is_docx(data):
        return "docx"
    raise IntakeError(415, "Upload a PDF or DOCX CV.")


def _is_docx(data: bytes) -> bool:
    if not data.startswith(b"PK"):
        return False
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            uncompressed = sum(info.file_size for info in archive.infolist())
            if uncompressed > MAX_BYTES:
                raise IntakeError(413, "File is larger than 15 MB.")
            names = set(archive.namelist())
    except zipfile.BadZipFile:
        return False
    return "word/document.xml" in names


def _extract_docx(data: bytes) -> tuple[None, str]:
    try:
        document = Document(BytesIO(data))
    except Exception as exc:
        raise IntakeError(400, "This Word file could not be read.") from exc

    chunks: list[str] = []
    for paragraph in document.paragraphs:
        line = paragraph.text.strip()
        if line:
            chunks.append(line)
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                chunks.append(" | ".join(cells))
    return None, "\n".join(chunks)


def _cap_text(text: str) -> str:
    if len(text) <= MAX_TEXT_CHARS:
        return text
    return text[:MAX_TEXT_CHARS]


def _store(profile_id: str, suffix: str, data: bytes, text: str, pages: int | None) -> None:
    folder = upload_root() / profile_id
    folder.mkdir(parents=True, exist_ok=False)
    (folder / f"source{suffix}").write_bytes(data)
    (folder / "text.txt").write_text(text, encoding="utf-8")
    meta = {"pages": pages, "kind": suffix.removeprefix(".")}
    (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
