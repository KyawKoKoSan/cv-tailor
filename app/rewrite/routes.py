"""HTTP routes for tailored CV drafts."""

from html import escape

from fastapi import APIRouter, HTTPException, Response
from openai import OpenAIError

from app import llm
from app.jobs.store import get_latest_confirmed_job
from app.match.service import (
    MatchRecordMismatch,
    MatchRecordNotFound,
    StaleMatchRecord,
    evaluate_and_save_match,
    require_current_match_record,
)
from app.profile.store import get_confirmed_profile_version, get_latest_confirmed_profile
from app.rewrite.draft import build_diff, draft_cv, set_claim_origins
from app.rewrite.export import export_docx, export_pdf
from app.rewrite.schemas import (
    ClaimApprovalRequest,
    CvDocument,
    CvDraftResponse,
    CvDraftVersionsResponse,
    DraftRequest,
)
from app.rewrite.store import get_draft, get_draft_versions, save_edited_draft
from app.rewrite.verification import (
    blocked_claim_reviews,
    validate_claim_sources,
    verify_claims,
)

router = APIRouter(prefix="/cv", tags=["CV drafts"])


@router.post(
    "/drafts",
    response_model=CvDraftResponse,
    summary="Generate a claim-verified tailored CV draft",
    responses={
        404: {"description": "No confirmed profile or reviewed job was found"},
        409: {"description": "The selected match is outdated"},
        422: {"description": "The selected match belongs to different profile or job inputs"},
        502: {"description": "The model provider failed or generated unsupported claims"},
        503: {"description": "The model provider is not configured"},
    },
)
async def create_cv_draft(request: DraftRequest) -> CvDraftResponse:
    """Generate a tailored CV from the newest confirmed inputs."""
    profile = get_latest_confirmed_profile(request.profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="No confirmed profile version was found.")
    job = get_latest_confirmed_job(request.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No reviewed job version was found.")
    try:
        if request.match_id is not None:
            match = require_current_match_record(
                request.match_id,
                profile_id=request.profile_id,
                profile_version=profile.version,
                job_id=request.job_id,
                job_version=job.version,
            )
        else:
            match = await evaluate_and_save_match(
                profile_id=request.profile_id,
                profile_version=profile.version,
                profile=profile.profile,
                job_id=request.job_id,
                job_version=job.version,
                job=job.job,
            )
        return await draft_cv(request, profile, job.job, job.version, match)
    except MatchRecordNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MatchRecordMismatch as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except StaleMatchRecord as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except llm.LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except llm.LLMOutputError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except OpenAIError as exc:
        raise HTTPException(
            status_code=502,
            detail="The model provider request failed. Check the provider configuration and retry.",
        ) from exc


@router.get(
    "/drafts/{draft_id}",
    response_model=CvDraftResponse,
    responses={404: {"description": "CV draft was not found"}},
)
async def read_cv_draft(draft_id: str) -> CvDraftResponse:
    """Retrieve a saved tailored CV draft and its profile diff."""
    draft = get_draft(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    return draft


@router.get(
    "/drafts/{draft_id}/versions",
    response_model=CvDraftVersionsResponse,
    responses={404: {"description": "CV draft was not found"}},
)
async def read_cv_draft_versions(draft_id: str) -> CvDraftVersionsResponse:
    """Return all saved versions of a tailored CV draft."""
    versions = get_draft_versions(draft_id)
    if versions is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    return versions


@router.get(
    "/drafts/{draft_id}/editor",
    response_class=Response,
    responses={404: {"description": "CV draft was not found"}},
)
async def cv_draft_editor(draft_id: str) -> Response:
    """Serve a minimal browser editor and live CV preview."""
    if get_draft(draft_id) is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    safe_id = escape(draft_id, quote=True)
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Review tailored CV</title>
  <style>
    :root {{ color-scheme: light; font-family: Arial, sans-serif; color: #172b3a; }}
    body {{ margin: 0; background: #f3f6f8; }}
    main {{ max-width: 1180px; margin: 0 auto; padding: 24px; }}
    h1 {{ margin: 0 0 16px; }}
    .layout {{ display: grid; grid-template-columns: minmax(300px, 1fr)
      minmax(320px, 1fr); gap: 20px; }}
    .panel, #preview {{ background: white; border: 1px solid #d5dee5;
      border-radius: 8px; padding: 20px; }}
    textarea {{ box-sizing: border-box; width: 100%; min-height: 65vh;
      font: 13px/1.5 ui-monospace, monospace; }}
    button, a {{ display: inline-block; margin: 12px 8px 0 0;
      padding: 9px 13px; border-radius: 5px; }}
    button {{ color: white; background: #176b87; border: 0; cursor: pointer; }}
    a {{ color: #176b87; }}
    #status {{ min-height: 1.5em; }}
    #preview {{ line-height: 1.5; }}
    #preview h1 {{ text-align: center; color: #234e70; }}
    #preview h2 {{ color: #234e70; font-size: 1.05rem; border-bottom: 1px solid #d5dee5; }}
    #preview h3 {{ font-size: 1rem; margin-bottom: 4px; }}
    #preview ul {{ margin-top: 4px; }}
    .provenance {{ display: inline-block; padding: 2px 7px; border-radius: 999px;
      color: #46745a; background: #f0f7ef; font-size: .75rem; }}
    .claim-review {{ display: grid; grid-template-columns: auto 1fr auto;
      align-items: start; gap: 8px; padding: 8px; border-bottom: 1px solid #e8ebe5; }}
    .claim-review strong {{ font-size: .8rem; }}
    .claim-review small {{ display: block; color: #65736b; margin-top: 3px; }}
    .claim-status {{ font-size: .72rem; font-weight: 700; text-transform: uppercase; }}
    .claim-status.supported {{ color: #26734f; }}
    .claim-status.uncertain {{ color: #8a6518; }}
    .claim-status.unsupported, .claim-status.contradicted {{ color: #a63d37; }}
    @media (max-width: 760px) {{
      .layout {{ grid-template-columns: 1fr; }}
      textarea {{ min-height: 40vh; }}
    }}
    @media print {{
      body {{ background: white; }}
      main {{ max-width: none; padding: 0; }}
      h1.page-title, .editor-panel {{ display: none; }}
      .layout {{ display: block; }}
      #preview {{ border: 0; padding: 0; }}
    }}
  </style>
</head>
<body>
<main>
  <h1 class="page-title">Review and edit your tailored CV</h1>
  <div class="layout">
    <section class="panel editor-panel">
      <label for="document">Edit the CV JSON. Keep source_paths attached to supported
        claims.</label>
      <textarea id="document" spellcheck="false"></textarea>
      <div>
        <button id="save" type="button">Save as new version</button>
        <button id="verify" type="button">Verify all claims</button>
        <button id="print" type="button">Print / Save PDF</button>
        <a href="/cv/drafts/{safe_id}/export.docx">Download Word</a>
        <a href="/cv/drafts/{safe_id}/export.pdf">Download PDF</a>
      </div>
      <p id="status" role="status"></p>
      <h2>Claim verification</h2>
      <div id="claim-review-list"></div>
    </section>
    <section id="preview" aria-label="CV preview"></section>
  </div>
</main>
<script>
const draftId = "{safe_id}";
const editor = document.querySelector("#document");
const preview = document.querySelector("#preview");
const status = document.querySelector("#status");
const reviewList = document.querySelector("#claim-review-list");
const add = (parent, tag, text, className) => {{
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  parent.append(node);
  return node;
}};
const section = (title, values) => {{
  if (!values || !values.length) return;
  add(preview, "h2", title);
  const list = add(preview, "ul");
  values.forEach(value => add(list, "li", value));
}};
const render = doc => {{
  preview.replaceChildren();
  add(preview, "h1", doc.full_name.text);
  if (doc.location) add(preview, "p", doc.location.text);
  const contacts = [doc.email, doc.phone, doc.linkedin_url, doc.github_url, doc.portfolio_url]
    .filter(Boolean).map(item => item.text);
  if (contacts.length) add(preview, "p", contacts.join(" · "));
  if (doc.summary) {{
    add(preview, "h2", "Professional Summary");
    add(preview, "p", doc.summary.text);
  }}
  section("Skills", doc.skills.map(item => item.text));
  section("Projects", doc.projects.map(item => item.text));
  section("Certifications", doc.certifications.map(item => item.text));
  section("Awards", doc.awards.map(item => item.text));
  section("Publications", doc.publications.map(item => item.text));
  if (doc.experience.length) {{
    add(preview, "h2", "Experience");
    doc.experience.forEach(role => {{
      add(preview, "h3", role.title.text + " | " + role.company.text);
      const sourceClaims = [role.title, role.company, role.start_date, role.end_date,
        ...role.bullets].filter(Boolean);
      if (sourceClaims.some(item => item.source_origin && item.source_origin !== "cv"))
        add(preview, "p", "Includes user-confirmed details not in the uploaded CV", "provenance");
      const dates = [role.start_date?.text, role.end_date?.text].filter(Boolean).join(" – ");
      if (dates) add(preview, "p", dates);
      if (role.bullets.length) {{
        const bullets = add(preview, "ul");
        role.bullets.forEach(item => add(bullets, "li", item.text));
      }}
    }});
  }} else if (review.status === "uncertain" && review.user_approved) {{
    add(row, "span", "Approved for export");
  }}
  section("Education", doc.education.map(item => item.text));
  section("Languages", doc.languages.map(item => item.text));
}};
const readEditor = () => JSON.parse(editor.value);
const renderReviews = data => {{
  reviewList.replaceChildren();
  const reviews = data.claim_reviews || [];
  const exportReady = reviews.every(item => item.status === "supported" ||
    (item.status === "uncertain" && item.user_approved));
  document.querySelectorAll('a[href$="export.docx"], a[href$="export.pdf"]').forEach(link => {{
    link.setAttribute("aria-disabled", String(!exportReady));
    link.style.opacity = exportReady ? "1" : ".5";
  }});
  reviews.forEach(review => {{
    const row = add(reviewList, "div", undefined, "claim-review");
    add(row, "span", review.status, "claim-status " + review.status);
    const details = add(row, "div");
    add(details, "strong", review.path);
    add(details, "small", review.explanation);
    if (review.evidence_paths.length)
      add(details, "small", "Evidence: " + review.evidence_paths.join(", "));
    if (review.status === "uncertain" && !review.user_approved) {{
      const approve = add(row, "button", "Approve uncertainty");
      approve.addEventListener("click", async () => {{
        try {{
          const response = await fetch("/cv/drafts/" + draftId + "/approve-uncertain", {{
            method: "POST",
            headers: {{ "Content-Type": "application/json" }},
            body: JSON.stringify({{ claim_paths: [review.path] }})
          }});
          const result = await response.json();
          if (!response.ok) throw new Error(JSON.stringify(result.detail ?? result));
          applyDraft(result);
        }} catch (error) {{ status.textContent = "Approval failed: " + error.message; }}
      }});
    }}
  }});
  if (!exportReady) status.textContent =
    "Resolve unsupported or contradicted claims and approve " +
    "uncertain claims before export.";
  return exportReady;
}};
const applyDraft = data => {{
  editor.value = JSON.stringify(data.document, null, 2);
  render(data.document);
  const exportReady = renderReviews(data);
  status.textContent = exportReady
    ? "Saved as version " + data.version + "."
    : "Saved as version " + data.version + ". Resolve claim reviews before export.";
}};
editor.addEventListener("input", () => {{
  try {{ render(readEditor()); status.textContent = ""; }}
  catch {{ status.textContent = "The JSON is not valid yet; preview is unchanged."; }}
}});
document.querySelector("#save").addEventListener("click", async () => {{
  try {{
    const response = await fetch("/cv/drafts/" + draftId, {{
      method: "PUT",
      headers: {{ "Content-Type": "application/json" }},
      body: JSON.stringify(readEditor())
    }});
    const result = await response.json();
    if (!response.ok) throw new Error(JSON.stringify(result.detail ?? result));
    applyDraft(result);
  }} catch (error) {{ status.textContent = "Save failed: " + error.message; }}
}});
document.querySelector("#verify").addEventListener("click", async () => {{
  try {{
    const response = await fetch("/cv/drafts/" + draftId + "/verify", {{ method: "POST" }});
    const result = await response.json();
    if (!response.ok) throw new Error(JSON.stringify(result.detail ?? result));
    applyDraft(result);
  }} catch (error) {{ status.textContent = "Verification failed: " + error.message; }}
}});
document.querySelector("#print").addEventListener("click", () => window.print());
fetch("/cv/drafts/" + draftId)
  .then(response => {{
    if (!response.ok) throw new Error("Could not load CV draft.");
    return response.json();
  }})
  .then(data => {{
    editor.value = JSON.stringify(data.document, null, 2);
    render(data.document);
    renderReviews(data);
  }})
  .catch(error => {{ status.textContent = error.message; }});
</script>
</body>
</html>"""
    return Response(content=html, media_type="text/html; charset=utf-8")


@router.put(
    "/drafts/{draft_id}",
    response_model=CvDraftResponse,
    responses={
        404: {"description": "CV draft or its confirmed profile was not found"},
        422: {"description": "Edited CV contains source paths not found in the confirmed profile"},
        502: {"description": "The model provider failed to verify the claims"},
        503: {"description": "The model provider is not configured"},
    },
)
async def edit_cv_draft(draft_id: str, document: CvDocument) -> CvDraftResponse:
    """Save validated user edits as a new immutable CV draft version."""
    current = get_draft(draft_id)
    if current is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    profile = get_confirmed_profile_version(current.profile_id, current.profile_version)
    if profile is None:
        raise HTTPException(
            status_code=404,
            detail="The confirmed profile version used by this draft was not found.",
        )
    violations = validate_claim_sources(document, profile.profile)
    if violations:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Edited CV contains source paths not found in the confirmed profile.",
                "claim_violations": [item.model_dump() for item in violations],
            },
        )
    set_claim_origins(document, profile.profile)
    try:
        reviews = await verify_claims(document, profile.profile)
    except llm.LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except llm.LLMOutputError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except OpenAIError as exc:
        raise HTTPException(
            status_code=502,
            detail="The model provider request failed. Check the provider configuration and retry.",
        ) from exc
    saved = save_edited_draft(
        draft_id,
        document,
        build_diff(profile.profile, document),
        claim_reviews=reviews,
    )
    if saved is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    return saved


@router.post(
    "/drafts/{draft_id}/verify",
    response_model=CvDraftResponse,
    responses={
        404: {"description": "CV draft or its confirmed profile was not found"},
        422: {"description": "CV contains unknown source paths"},
        502: {"description": "The model provider failed to verify the claims"},
        503: {"description": "The model provider is not configured"},
    },
)
async def verify_cv_draft(draft_id: str) -> CvDraftResponse:
    """Verify all claims in the latest saved draft in a single model request."""
    current = get_draft(draft_id)
    if current is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    profile = get_confirmed_profile_version(current.profile_id, current.profile_version)
    if profile is None:
        raise HTTPException(
            status_code=404,
            detail="The confirmed profile version used by this draft was not found.",
        )
    violations = validate_claim_sources(current.document, profile.profile)
    if violations:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "CV contains source paths not found in the confirmed profile.",
                "claim_violations": [item.model_dump() for item in violations],
            },
        )
    try:
        reviews = await verify_claims(current.document, profile.profile)
    except llm.LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except llm.LLMOutputError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except OpenAIError as exc:
        raise HTTPException(
            status_code=502,
            detail="The model provider request failed. Check the provider configuration and retry.",
        ) from exc
    saved = save_edited_draft(
        draft_id,
        current.document,
        current.diff,
        claim_reviews=reviews,
    )
    if saved is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    return saved


@router.post(
    "/drafts/{draft_id}/approve-uncertain",
    response_model=CvDraftResponse,
    responses={
        404: {"description": "CV draft was not found"},
        422: {"description": "Only uncertain claims can be approved"},
    },
)
async def approve_uncertain_claims(
    draft_id: str,
    request: ClaimApprovalRequest,
) -> CvDraftResponse:
    """Record the user's explicit approval for selected uncertain claims."""
    current = get_draft(draft_id)
    if current is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    if len(set(request.claim_paths)) != len(request.claim_paths):
        raise HTTPException(status_code=422, detail="Claim paths must not be repeated.")
    reviews = {review.path: review for review in current.claim_reviews}
    for path in request.claim_paths:
        review = reviews.get(path)
        if review is None or review.status != "uncertain":
            raise HTTPException(
                status_code=422,
                detail=f"Claim {path!r} is not marked uncertain and cannot be approved.",
            )
    updated_reviews = [
        review.model_copy(update={"user_approved": True})
        if review.path in request.claim_paths
        else review
        for review in current.claim_reviews
    ]
    if updated_reviews == current.claim_reviews:
        return current
    saved = save_edited_draft(
        draft_id,
        current.document,
        current.diff,
        claim_reviews=updated_reviews,
    )
    if saved is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    return saved


@router.get(
    "/drafts/{draft_id}/export.docx",
    responses={
        404: {"description": "CV draft was not found"},
        409: {"description": "Claim verification or user approval is incomplete"},
    },
)
async def download_cv_docx(draft_id: str) -> Response:
    """Download the latest saved CV draft as a Word document."""
    draft = get_draft(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    _require_exportable_claims(draft)
    return Response(
        content=export_docx(draft.document),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": (
                f'attachment; filename="cv-tailored-{draft_id}-v{draft.version}.docx"'
            )
        },
    )


@router.get(
    "/drafts/{draft_id}/export.pdf",
    responses={
        404: {"description": "CV draft was not found"},
        409: {"description": "Claim verification or user approval is incomplete"},
    },
)
async def download_cv_pdf(draft_id: str) -> Response:
    """Download the latest saved CV draft as a PDF."""
    draft = get_draft(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    _require_exportable_claims(draft)
    return Response(
        content=export_pdf(draft.document),
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'attachment; filename="cv-tailored-{draft_id}-v{draft.version}.pdf"'
            )
        },
    )


def _require_exportable_claims(draft: CvDraftResponse) -> None:
    blocked = blocked_claim_reviews(draft.claim_reviews)
    if blocked:
        raise HTTPException(
            status_code=409,
            detail={
                "message": (
                    "Resolve unsupported or contradicted claims and explicitly approve "
                    "uncertain claims before exporting this CV."
                ),
                "claim_reviews": [review.model_dump() for review in blocked],
            },
        )
