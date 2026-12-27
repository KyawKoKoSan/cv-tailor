"""Generate Word and PDF files from a structured CV document."""

from __future__ import annotations

import unicodedata
from html import escape
from io import BytesIO
from pathlib import Path
from threading import Lock

from docx import Document
from docx.document import Document as DocumentType
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
)

from app.rewrite.schemas import CvDocument

_SECTION_COLOR = "234E70"
_FONT_DIR = Path(__file__).resolve().parent / "fonts"
_PDF_FONTS = (
    ("CvSans", "CvSans-Bold", "NotoSans-Regular.ttf", "NotoSans-Bold.ttf"),
    ("CvThai", "CvThai-Bold", "NotoSansThai-Regular.ttf", "NotoSansThai-Bold.ttf"),
    ("CvMyanmar", "CvMyanmar-Bold", "NotoSansMyanmar-Regular.ttf", "NotoSansMyanmar-Bold.ttf"),
    (
        "CvDevanagari",
        "CvDevanagari-Bold",
        "NotoSansDevanagari-Regular.ttf",
        "NotoSansDevanagari-Bold.ttf",
    ),
    ("CvCJK", "CvCJK-Bold", "NotoSansCJK-Regular.ttf", "NotoSansCJK-Bold.ttf"),
)
_FONT_LOCK = Lock()
_fonts_ready = False


def export_docx(document: CvDocument) -> bytes:
    output = BytesIO()
    word = Document()
    section = word.sections[0]
    section.top_margin = Inches(0.55)
    section.bottom_margin = Inches(0.55)
    section.left_margin = Inches(0.7)
    section.right_margin = Inches(0.7)

    title = word.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run(document.full_name.text)
    run.bold = True
    run.font.size = Pt(20)
    run.font.color.rgb = RGBColor.from_string(_SECTION_COLOR)
    if document.location:
        contact = word.add_paragraph(document.location.text)
        contact.alignment = WD_ALIGN_PARAGRAPH.CENTER
    contact_details = _contact_details(document)
    if contact_details:
        contact = word.add_paragraph(" · ".join(contact_details))
        contact.alignment = WD_ALIGN_PARAGRAPH.CENTER
    provenance = _source_provenance(document)
    if provenance:
        word.core_properties.comments = f"CV Tailor source provenance: {provenance}"

    if document.summary:
        _docx_heading(word, "Professional Summary")
        word.add_paragraph(document.summary.text)
    if document.skills:
        _docx_heading(word, "Skills")
        word.add_paragraph(" • ".join(item.text for item in document.skills))
    if document.experience:
        _docx_heading(word, "Experience")
        for item in document.experience:
            title_line = word.add_paragraph()
            role = title_line.add_run(item.title.text)
            role.bold = True
            title_line.add_run(f" | {item.company.text}")
            dates = _date_range(
                item.start_date.text if item.start_date else None,
                item.end_date.text if item.end_date else None,
            )
            if dates:
                date_line = word.add_paragraph(dates)
                date_line.paragraph_format.space_after = Pt(2)
            for bullet in item.bullets:
                paragraph = word.add_paragraph(style="List Bullet")
                paragraph.paragraph_format.space_after = Pt(2)
                paragraph.add_run(bullet.text)
    for heading, items in (
        ("Projects", document.projects),
        ("Certifications", document.certifications),
        ("Awards", document.awards),
        ("Publications", document.publications),
    ):
        if items:
            _docx_heading(word, heading)
            for item in items:
                word.add_paragraph(item.text, style="List Bullet")
    if document.education:
        _docx_heading(word, "Education")
        for item in document.education:
            word.add_paragraph(item.text)
    if document.languages:
        _docx_heading(word, "Languages")
        word.add_paragraph(", ".join(item.text for item in document.languages))

    word.save(output)
    return output.getvalue()


def export_pdf(document: CvDocument) -> bytes:
    _ensure_pdf_fonts()
    output = BytesIO()
    styles = getSampleStyleSheet()
    name_style = ParagraphStyle(
        "CvName",
        parent=styles["Title"],
        fontName="CvSans-Bold",
        fontSize=20,
        leading=24,
        textColor=colors.HexColor(f"#{_SECTION_COLOR}"),
        alignment=TA_CENTER,
        spaceAfter=3,
    )
    contact_style = ParagraphStyle(
        "CvContact",
        parent=styles["Normal"],
        fontName="CvSans",
        alignment=TA_CENTER,
        spaceAfter=10,
    )
    section_style = ParagraphStyle(
        "CvSection",
        parent=styles["Heading2"],
        fontName="CvSans-Bold",
        fontSize=12,
        leading=14,
        textColor=colors.HexColor(f"#{_SECTION_COLOR}"),
        spaceBefore=9,
        spaceAfter=4,
        keepWithNext=True,
    )
    role_style = ParagraphStyle(
        "CvRole",
        parent=styles["Normal"],
        fontName="CvSans-Bold",
        spaceBefore=3,
        spaceAfter=2,
        keepWithNext=True,
    )
    body_style = ParagraphStyle(
        "CvBody",
        parent=styles["BodyText"],
        fontName="CvSans",
        fontSize=9.5,
        leading=12,
        spaceAfter=3,
    )
    bullet_style = ParagraphStyle(
        "CvBullet",
        parent=body_style,
        leftIndent=12,
        firstLineIndent=-8,
        bulletIndent=0,
    )
    story: list[Flowable] = [
        Paragraph(_pdf_markup(document.full_name.text, bold=True), name_style),
    ]
    if document.location:
        story.append(Paragraph(_pdf_markup(document.location.text), contact_style))
    contact_details = _contact_details(document)
    if contact_details:
        story.append(
            Paragraph(" · ".join(_pdf_markup(item) for item in contact_details), contact_style)
        )
    if document.summary:
        _pdf_section(story, "Professional Summary", section_style)
        story.append(Paragraph(_pdf_markup(document.summary.text), body_style))
    if document.skills:
        _pdf_section(story, "Skills", section_style)
        skills = " • ".join(_pdf_markup(item.text) for item in document.skills)
        story.append(Paragraph(skills, body_style))
    if document.experience:
        _pdf_section(story, "Experience", section_style)
        for item in document.experience:
            heading = (
                f"{_pdf_markup(item.title.text, bold=True)} | "
                f"{_pdf_markup(item.company.text, bold=True)}"
            )
            dates = _date_range(
                item.start_date.text if item.start_date else None,
                item.end_date.text if item.end_date else None,
            )
            if dates:
                heading += f" | {_pdf_markup(dates)}"
            block: list[Flowable] = [Paragraph(heading, role_style)]
            block.extend(
                Paragraph(f"&#8226; {_pdf_markup(bullet.text)}", bullet_style)
                for bullet in item.bullets
            )
            story.append(KeepTogether(block))
    for heading, items in (
        ("Projects", document.projects),
        ("Certifications", document.certifications),
        ("Awards", document.awards),
        ("Publications", document.publications),
    ):
        if items:
            _pdf_section(story, heading, section_style)
            story.extend(
                Paragraph(f"&#8226; {_pdf_markup(item.text)}", bullet_style) for item in items
            )
    if document.education:
        _pdf_section(story, "Education", section_style)
        story.extend(Paragraph(_pdf_markup(item.text), body_style) for item in document.education)
    if document.languages:
        _pdf_section(story, "Languages", section_style)
        languages = ", ".join(_pdf_markup(item.text) for item in document.languages)
        story.append(Paragraph(languages, body_style))

    pdf = SimpleDocTemplate(
        output,
        pagesize=letter,
        rightMargin=0.65 * inch,
        leftMargin=0.65 * inch,
        topMargin=0.5 * inch,
        bottomMargin=0.5 * inch,
        title=document.full_name.text,
        author="CV Tailor",
    )
    provenance = _source_provenance(document)

    def set_metadata(canvas: Canvas, _: object) -> None:
        canvas.setTitle(document.full_name.text)
        canvas.setAuthor("CV Tailor")
        if provenance:
            canvas.setSubject(f"Source provenance: {provenance}")

    pdf.build(story, onFirstPage=set_metadata, onLaterPages=set_metadata)
    return output.getvalue()


def _docx_heading(document: DocumentType, title: str) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(8)
    paragraph.paragraph_format.space_after = Pt(4)
    run = paragraph.add_run(title.upper())
    run.bold = True
    run.font.size = Pt(11)
    run.font.color.rgb = RGBColor.from_string(_SECTION_COLOR)


def _pdf_section(story: list[Flowable], title: str, style: ParagraphStyle) -> None:
    story.append(Paragraph(_pdf_markup(title, bold=True), style))


def _ensure_pdf_fonts() -> None:
    global _fonts_ready
    if _fonts_ready:
        return
    with _FONT_LOCK:
        if _fonts_ready:
            return
        for regular_name, bold_name, regular_file, bold_file in _PDF_FONTS:
            pdfmetrics.registerFont(  # pyright: ignore[reportUnknownMemberType]
                TTFont(regular_name, str(_FONT_DIR / regular_file))
            )
            pdfmetrics.registerFont(  # pyright: ignore[reportUnknownMemberType]
                TTFont(bold_name, str(_FONT_DIR / bold_file))
            )
            pdfmetrics.registerFontFamily(  # pyright: ignore[reportUnknownMemberType]
                regular_name,
                normal=regular_name,
                bold=bold_name,
                italic=regular_name,
                boldItalic=bold_name,
            )
        _fonts_ready = True


def _pdf_markup(text: str, *, bold: bool = False) -> str:
    _ensure_pdf_fonts()
    parts: list[str] = []
    current_font: str | None = None
    current: list[str] = []
    for char in text:
        font_name = _font_for_char(char, bold=bold, fallback=current_font)
        if current_font is not None and font_name != current_font and current:
            parts.append(_font_span(current_font, "".join(current)))
            current = []
        current_font = font_name
        current.append(char)
    if current_font is not None and current:
        parts.append(_font_span(current_font, "".join(current)))
    return "".join(parts)


def _font_span(font_name: str, text: str) -> str:
    return f"<font name='{font_name}'>{escape(text)}</font>"


def _font_for_char(char: str, *, bold: bool, fallback: str | None) -> str:
    if (
        fallback is not None
        and _font_has_glyph(fallback, char)
        and (
            char.isspace()
            or unicodedata.combining(char)
            or unicodedata.category(char).startswith("P")
        )
    ):
        return fallback
    for regular_name, bold_name, _regular_file, _bold_file in _PDF_FONTS:
        font_name = bold_name if bold else regular_name
        if _font_has_glyph(font_name, char):
            return font_name
    return "CvSans-Bold" if bold else "CvSans"


def _font_has_glyph(font_name: str, char: str) -> bool:
    font = pdfmetrics.getFont(font_name)
    if not isinstance(font, TTFont):
        return False
    glyph = font.face.charToGlyph.get(ord(char), 0)
    return glyph != 0


def _date_range(start: str | None, end: str | None) -> str:
    if start and end:
        return f"{start} – {end}"
    return start or end or ""


def _source_provenance(document: CvDocument) -> str:
    claims = [document.full_name]
    claims.extend(
        claim
        for claim in (
            document.location,
            document.summary,
            document.email,
            document.phone,
            document.linkedin_url,
            document.github_url,
            document.portfolio_url,
        )
        if claim is not None
    )
    claims.extend(document.skills)
    claims.extend(document.education)
    claims.extend(document.languages)
    claims.extend(document.projects)
    claims.extend(document.certifications)
    claims.extend(document.awards)
    claims.extend(document.publications)
    for experience in document.experience:
        claims.extend((experience.title, experience.company))
        if experience.start_date:
            claims.append(experience.start_date)
        if experience.end_date:
            claims.append(experience.end_date)
        claims.extend(experience.bullets)
    paths = sorted(
        {path for claim in claims if claim.source_origin != "cv" for path in claim.source_paths}
    )
    return ", ".join(paths)[:1_000]


def _contact_details(document: CvDocument) -> list[str]:
    return [
        claim.text
        for claim in (
            document.email,
            document.phone,
            document.linkedin_url,
            document.github_url,
            document.portfolio_url,
        )
        if claim is not None
    ]
