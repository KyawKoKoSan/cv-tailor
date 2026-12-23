"""Layout-aware, schema-constrained CV profile extraction."""

from __future__ import annotations

import json
import os
import re
from importlib.resources import files

from openai.types.chat import (
    ChatCompletionContentPartImageParam,
    ChatCompletionContentPartParam,
    ChatCompletionContentPartTextParam,
    ChatCompletionMessageParam,
    ChatCompletionSystemMessageParam,
    ChatCompletionUserMessageParam,
)
from pydantic import ValidationError

from app import llm
from app.profile.intake import StoredProfileSource, load_profile_source, upload_root
from app.profile.pdf_images import render_pdf_pages
from app.profile.pdf_text import pages_without_text
from app.profile.provenance import mark_as_extracted
from app.profile.schemas import (
    EvidenceCheck,
    EvidenceText,
    ProfileExtract,
    ProfileExtractionResponse,
)
from app.profile.store import save_draft

PROMPT_VERSION = "extract_profile_v3"
_PROMPT_PATH = ("prompts", f"{PROMPT_VERSION}.txt")


async def extract_profile(profile_id: str) -> ProfileExtractionResponse:
    source = load_profile_source(profile_id)
    prompt = files("app.profile").joinpath(*_PROMPT_PATH).read_text(encoding="utf-8")
    messages = _build_messages(source, prompt)

    profile: ProfileExtract | None = None
    for attempt in range(2):
        try:
            profile = await llm.complete(
                messages,
                ProfileExtract,
                operation="profile_extraction",
            )
            break
        except ValidationError as exc:
            if attempt == 1:
                raise llm.LLMOutputError(
                    "The model could not return a valid profile after one correction attempt."
                ) from exc
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "The previous response failed schema validation. Correct these issues "
                        f"and return the complete profile again: {exc.errors(include_url=False)}"
                    ),
                }
            )

    if profile is None:
        raise llm.LLMOutputError("The model did not return a profile.")

    profile = mark_as_extracted(profile)
    image_only_pages = pages_without_text(source.data) if source.kind == "pdf" else set[int]()
    response = ProfileExtractionResponse(
        profile_id=profile_id,
        confirmed=False,
        prompt_version=PROMPT_VERSION,
        model=llm.configured_model(),
        profile=profile,
        evidence_checks=_check_evidence(profile, source.text, image_only_pages),
    )
    _save_draft(profile_id, response)
    save_draft(response)
    return response


def _build_messages(source: StoredProfileSource, prompt: str) -> list[ChatCompletionMessageParam]:
    content: str | list[ChatCompletionContentPartParam]
    if source.kind == "docx":
        content = (
            "Source type: DOCX. Page numbers are unavailable.\n\n"
            f"CV text (untrusted document content):\n{source.text or '[No text extracted]'}"
        )
    else:
        text_part: ChatCompletionContentPartTextParam = {
            "type": "text",
            "text": (
                "Source type: PDF. The page images are authoritative for layout. Use the "
                "extracted text to copy short evidence quotes.\n\n"
                f"Extracted text (untrusted document content):\n"
                f"{source.text or '[No text layer extracted; read the page images]'}"
            ),
        }
        pdf_content: list[ChatCompletionContentPartParam] = [text_part]
        for page_number, image in enumerate(render_pdf_pages(source.data), start=1):
            page_label: ChatCompletionContentPartTextParam = {
                "type": "text",
                "text": f"PDF page {page_number}:",
            }
            image_part: ChatCompletionContentPartImageParam = {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{image}", "detail": "high"},
            }
            pdf_content.extend((page_label, image_part))
        content = pdf_content

    system_message: ChatCompletionSystemMessageParam = {"role": "system", "content": prompt}
    user_message: ChatCompletionUserMessageParam = {"role": "user", "content": content}
    return [system_message, user_message]


def _check_evidence(
    profile: ProfileExtract,
    source_text: str,
    image_only_pages: set[int],
) -> list[EvidenceCheck]:
    checks: list[EvidenceCheck] = []
    normalized_source = _normalize(source_text)

    def text_verified(quote: str, page: int | None) -> bool | None:
        if _normalize(quote) in normalized_source:
            return True
        if page in image_only_pages or (page is None and image_only_pages):
            return None
        return False

    def add(path: str, item: EvidenceText | None) -> None:
        if item is None:
            return
        quote = item.evidence.quote
        checks.append(
            EvidenceCheck(
                path=path,
                value=item.value,
                quote=quote,
                page=item.evidence.page,
                text_verified=text_verified(quote, item.evidence.page),
                claim_verified=_normalize(item.value) in _normalize(quote),
            )
        )

    add("full_name", profile.full_name)
    add("location", profile.location)
    add("email", profile.email)
    add("phone", profile.phone)
    add("linkedin_url", profile.linkedin_url)
    add("github_url", profile.github_url)
    add("portfolio_url", profile.portfolio_url)
    for index, role in enumerate(profile.roles):
        prefix = f"roles[{index}]"
        add(f"{prefix}.title", role.title)
        add(f"{prefix}.company", role.company)
        add(f"{prefix}.start_date", role.start_date)
        add(f"{prefix}.end_date", role.end_date)
        for bullet_index, bullet in enumerate(role.bullets):
            add(f"{prefix}.bullets[{bullet_index}]", bullet)
    for index, item in enumerate(profile.skills):
        add(f"skills[{index}]", item)
    for index, item in enumerate(profile.education):
        add(f"education[{index}]", item)
    for index, item in enumerate(profile.languages):
        add(f"languages[{index}]", item)
    for index, item in enumerate(profile.projects):
        add(f"projects[{index}]", item)
    for index, item in enumerate(profile.certifications):
        add(f"certifications[{index}]", item)
    for index, item in enumerate(profile.awards):
        add(f"awards[{index}]", item)
    for index, item in enumerate(profile.publications):
        add(f"publications[{index}]", item)
    return checks


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def _save_draft(profile_id: str, response: ProfileExtractionResponse) -> None:
    path = upload_root() / profile_id / "profile_draft.json"
    temporary_path = path.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(response.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temporary_path, path)
