"""Render uploaded PDF pages for layout-aware model extraction."""

# PyMuPDF's stubs mark some document and page members as unknown.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import base64
import math

import pymupdf

from app.profile.errors import IntakeError

_MAX_PIXELS_PER_PAGE = 2_000_000
_MAX_SCALE = 1.5


def render_pdf_pages(data: bytes) -> list[str]:
    """Return each PDF page as a base64-encoded PNG, with bounded render dimensions."""
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise IntakeError(400, "This file is not a readable PDF.") from exc

    try:
        images: list[str] = []
        for page in document:
            rect = page.rect
            page_area = max(float(rect.width) * float(rect.height), 1.0)
            scale = min(_MAX_SCALE, math.sqrt(_MAX_PIXELS_PER_PAGE / page_area))
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            images.append(base64.b64encode(pixmap.tobytes("png")).decode("ascii"))
        return images
    finally:
        document.close()
