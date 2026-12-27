"""CV file checks and plain-text extraction. No model calls."""

from __future__ import annotations

import json
import os
import re
import uuid
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Protocol, cast

from docx import Document
from docx.document import Document as DocumentType
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.profile.errors import IntakeError
from app.profile.pdf_text import extract_pdf_text

MAX_BYTES = 15 * 1024 * 1024
MAX_TEXT_CHARS = 20_000


class _BlockContainer(Protocol):
    def iter_inner_content(self) -> Iterable[Paragraph | Table]: ...


class _HeaderFooterBlock(_BlockContainer, Protocol):
    @property
    def is_linked_to_previous(self) -> bool: ...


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

    chunks = _header_lines(document)
    chunks.extend(_container_lines(document))
    chunks.extend(_footer_lines(document))
    return None, "\n".join(chunks)


def _header_lines(document: DocumentType) -> list[str]:
    return _section_part_lines(document, "header")


def _footer_lines(document: DocumentType) -> list[str]:
    return _section_part_lines(document, "footer")


def _section_part_lines(document: DocumentType, part: str) -> list[str]:
    lines: list[str] = []
    seen: set[str] = set()
    odd_and_even = bool(document.settings.odd_and_even_pages_header_footer)
    for index, section in enumerate(document.sections):
        blocks: list[_HeaderFooterBlock] = []
        if section.different_first_page_header_footer:
            first = section.first_page_header if part == "header" else section.first_page_footer
            blocks.append(cast(_HeaderFooterBlock, first))
        default = section.header if part == "header" else section.footer
        blocks.append(cast(_HeaderFooterBlock, default))
        if odd_and_even:
            even = section.even_page_header if part == "header" else section.even_page_footer
            blocks.append(cast(_HeaderFooterBlock, even))
        for block in blocks:
            if index > 0 and block.is_linked_to_previous:
                continue
            for line in _container_lines(block):
                if line not in seen:
                    seen.add(line)
                    lines.append(line)
    return lines


def _container_lines(container: _BlockContainer) -> list[str]:
    lines: list[str] = []
    for block in container.iter_inner_content():
        if isinstance(block, Paragraph):
            line = block.text.strip()
            if line:
                lines.append(line)
        else:
            lines.extend(_table_lines(block))
    return lines


def _table_lines(table: Table) -> list[str]:
    lines: list[str] = []
    for row in table.rows:
        cells: list[str] = []
        seen: list[int] = []
        for cell in row.cells:
            marker = id(cell._element)  # pyright: ignore[reportPrivateUsage]
            if marker in seen:
                continue
            seen.append(marker)
            text = " ".join(_container_lines(cell)).strip()
            if text:
                cells.append(text)
        if cells:
            lines.append(" | ".join(cells))
    return lines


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
