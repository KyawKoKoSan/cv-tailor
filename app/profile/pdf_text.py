"""Read page count and plain text from PDF bytes."""

# PyMuPDF's stubs mark page members as unknown under strict checking.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import pymupdf

from app.profile.errors import IntakeError

MIN_PAGES = 1
MAX_PAGES = 4


def extract_pdf_text(data: bytes) -> tuple[int, str]:
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise IntakeError(400, "This file is not a readable PDF.") from exc

    try:
        if document.needs_pass or document.is_encrypted:
            raise IntakeError(400, "This PDF is encrypted. Upload an unlocked CV.")
        pages = int(document.page_count)
        if pages < MIN_PAGES:
            raise IntakeError(400, "This PDF has no pages.")
        if pages > MAX_PAGES:
            raise IntakeError(
                400,
                f"Upload a CV of 1 to 4 pages. This PDF has {pages} pages.",
            )
        parts: list[str] = []
        for page in document:
            raw = page.get_text("text")
            if not isinstance(raw, str):
                raise IntakeError(400, "This PDF text could not be read.")
            parts.append(raw)
        return pages, "\n".join(parts).strip()
    finally:
        document.close()


def pages_without_text(data: bytes) -> set[int]:
    """Return the one-based numbers of pages that have no text layer, such as scans."""
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise IntakeError(400, "This file is not a readable PDF.") from exc
    try:
        has_text = [bool(str(page.get_text("text")).strip()) for page in document]
        return {number for number, found in enumerate(has_text, start=1) if not found}
    finally:
        document.close()
