# CV Tailor

CV Tailor turns a CV and a pasted job into an explainable match and an editable CV. You confirm the extracted profile, see why a job matches, edit the tailored CV, and download Word or PDF.

## Setup

```bash
uv sync
```

Copy `.env.example` to `.env` and set `LLM_API_KEY` before profile extraction, job extraction, matching, or CV drafting. `LLM_MODEL` must name a model that supports image input and structured outputs. `LLM_BASE_URL` is optional for an OpenAI-compatible provider. Uploaded CVs are stored under `UPLOAD_DIR` (`data/uploads` by default) and are not committed.

## Run

```bash
uv run --env-file .env uvicorn app.main:app --reload
```

For frontend development, run the API in one terminal and the Vite dashboard in another:

```bash
cd frontend
npm ci
npm run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173); Vite proxies API requests to the backend on port 8000. The API list is at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs), with the same list as a document at [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc).

Profile extraction, job extraction, semantic matching, and CV drafting send relevant confirmed CV facts or reviewed job criteria to the LLM provider configured by `LLM_BASE_URL` and `LLM_MODEL`. Each match request makes an additional provider call. Use only content you are comfortable processing with that provider. Review extracted evidence, match assessments, and generated CV claims yourself; prompt-injection defenses reduce risk but cannot guarantee model behavior.

## Docker Compose

Copy `.env.example` to `.env`, add your `LLM_API_KEY`, then start the API, SAQ worker, and Redis:

```bash
cp .env.example .env
docker compose up --build
```

The dashboard is available at [http://127.0.0.1:8000](http://127.0.0.1:8000), and the API docs remain at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). Compose publishes that port on localhost only. Compose mounts a
persistent volume shared by the API and worker for the SQLite database and uploaded files; Redis
uses its own persistent volume. Stop the services with `docker compose down`; stored data remains
in the volumes.

For development with automatic code updates, use the watched Docker stack:

```bash
./scripts/dev.sh
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). The development ports are also published on localhost only. Vite hot-reloads frontend edits, API edits
are synced into the container and reloaded, and Python edits restart the worker. A worker restart
can cancel an in-flight batch task, which may then be retried, so avoid editing code during active
batch work. Changes to Python dependencies rebuild the API and worker; frontend dependency changes
reinstall packages when the frontend container restarts. Use `./scripts/dev.sh logs` to follow output and
`./scripts/dev.sh down` to stop containers without deleting saved data. If port 5173 is occupied,
run `FRONTEND_PORT=5174 ./scripts/dev.sh`.

`POST /profile/upload` accepts one PDF or DOCX file. The type is taken from the bytes, not the filename. A PDF must be 1 to 4 pages and unlocked. Files over 15 MB are rejected. The response is the new profile id, the page count (`null` for DOCX), and the extracted text (capped at 20,000 characters).

```bash
curl -F "file=@cv.pdf" http://127.0.0.1:8000/profile/upload
```

Extract a structured, evidence-backed draft from an uploaded profile:

```bash
curl -X POST http://127.0.0.1:8000/profile/<profile_id>/extract
```

PDF extraction sends the extracted text and rendered page images together so the model can use
the visual layout to associate fields. DOCX extraction sends header text, body text, and footer
text, with tables kept in document order. The response is
an unconfirmed draft saved in SQLite and beside the uploaded source as `profile_draft.json`;
`evidence_checks` shows whether each quote appears in the extracted text and whether the
extracted value appears in that quote. `text_verified` is `null` when the quote comes from a PDF
page without a text layer, such as a scan, because there is no text to check it against. Those
checks do not prove the claim is true.

Retrieve the draft and its full version history, then confirm user-reviewed fields by sending the
edited profile object from that response:

```bash
curl http://127.0.0.1:8000/profile/<profile_id>
curl -X PUT http://127.0.0.1:8000/profile/<profile_id>/confirm \
  -H "Content-Type: application/json" \
  -d '{"full_name":null,"location":null,"roles":[],"skills":[],"education":[],"languages":[]}'
```

Confirmation creates a new SQLite version and preserves earlier versions. A profile remains an
unconfirmed draft until the user confirms it; later matching features must use confirmed versions
only. Confirmed profile fields stay editable; confirming again saves a new reviewed version.
In the app, you can add experience that was not in the uploaded CV; those details are marked
as user-confirmed, remain traceable through matching and CV claims, and are included in export
metadata. The server assigns these labels: values that match the latest extraction keep their
stored CV evidence, and changed or added values become user-confirmed regardless of the `source`
sent by the client. The profile also supports contact details, projects, certifications, awards, and
publications. These additional career facts remain evidence-linked and can be edited in the profile
review and tailored CV; contact details are excluded from matching and the CV drafting prompt, then
copied directly from the confirmed profile into the CV. `DATABASE_URL` defaults to
`sqlite:///./data/cv-tailor.db`.

## Phase 5: paste and extract a job

In the dashboard, paste one or more job descriptions on Target roles. Use **Add job** for each
extra description, then extract. One job is extracted immediately. Two or more jobs are queued
for background extraction, and each finished role appears in Saved roles for review.

Submit a pasted job description to create an evidence-backed, unconfirmed job draft:

```bash
curl -X POST http://127.0.0.1:8000/jobs/extract-form \
  --data-urlencode "description@job-description.txt"
```

In `/docs`, use **POST `/jobs/extract-form`** and paste the JD into its `description` field.
This form accepts quotes, commas, and newlines without JSON escaping. The original
`POST /jobs/extract` JSON endpoint remains available for API clients.

The response includes the extracted title, company, location, seniority, and requirements.
Requirements are classified as `must`, `nice`, or `unspecified`, and typed as either `role_fit` or
`eligibility`; review both labels before confirming. Every extracted value includes a supporting
quote, and `evidence_checks` reports whether that quote appears in the supplied text.
Retrieve job versions with `GET /jobs/<job_id>`. Correct fields or classifications in the returned
`job` object and send it to `PUT /jobs/<job_id>/confirm`; this creates a reviewed version without
overwriting the extraction draft. Reviewed role fields stay editable, and confirming again saves
another reviewed version.

## Phase 6: explainable match score

Score the newest confirmed profile version against the newest reviewed job version:

```bash
curl -X POST http://127.0.0.1:8000/matches \
  -H "Content-Type: application/json" \
  -d '{"profile_id":"<profile_id>","job_id":"<job_id>"}'
```

The model compares each reviewed requirement with confirmed profile facts and cites source paths.
It distinguishes strong, partial, and unsupported evidence; the application—not the model—then
calculates the score. Must-haves are weighted at 60 points, nice-to-haves at 20, seniority at 10,
and location at 10. Partial evidence earns half credit, unsupported requirements earn none, and
missing must-haves reduce their category score rather than applying a blanket score cap. Only
available factors count toward the final percentage. Remote roles receive full location credit;
otherwise location is scored when both sides name the same place, including a city with or without
its country or region. A country or region alone does not match a city in that place. The response
includes the per-requirement assessment, cited profile evidence, gaps, and factor explanations.
Scores are estimates, not hiring decisions; verify the evidence yourself.

Each analysis is saved as an immutable match record tied to exact profile and job versions.
Retrieve records for a pair with `GET /matches?profile_id=<profile_id>&job_id=<job_id>`, or one
record with `GET /matches/<match_id>`. A record is reported as outdated when either input has a newer
confirmed version; recalculate to create a fresh record. Role-fit score, evidence coverage, and hard
eligibility are shown separately. Eligibility constraints are explicitly classified during job
review; missing evidence is `unknown`, and a constraint is `not_met` only when profile evidence
directly contradicts it. Low scores and eligibility warnings do not block drafting or tracking.
Pass the selected `match_id` to CV drafting or application creation to keep those actions tied to
that exact, current evaluation.

## Phase 7: tailored CV draft

Generate a tailored CV only from confirmed profile and reviewed job versions. The confirmed
profile must include a full name:

```bash
curl -X POST http://127.0.0.1:8000/cv/drafts \
  -H "Content-Type: application/json" \
  -d '{"profile_id":"<profile_id>","job_id":"<job_id>","match_id":"<match_id>"}'
```

Every generated claim carries source paths back to confirmed profile fields. A single batched
verification request classifies claims as supported, uncertain, unsupported, or contradicted.
Unsupported and contradicted claims must be corrected before export; uncertain claims require
explicit user approval. The response includes per-claim status, cited evidence, the structured CV,
selected match metadata, and a unified diff against the confirmed profile. Retrieve a saved draft with
`GET /cv/drafts/<draft_id>`.

To edit, copy the response's `document` object, update its `text` fields in JSON, and submit the
whole document to `PUT /cv/drafts/<draft_id>`. Keep each claim's `source_paths` tied to facts in
the confirmed profile. Each accepted edit is reverified in one request and saved as a new version.
Recheck existing drafts with `POST /cv/drafts/<draft_id>/verify`. Recheck uses the same claim
checks as save, so unsupported wording or numbers are rejected before the model is called.
Explicitly approve an uncertain claim before export by posting `{"claim_paths":["summary"]}` to
`/cv/drafts/<draft_id>/approve-uncertain`; approval is saved as a new version. Review history with
`GET /cv/drafts/<draft_id>/versions`, or download the latest version using:

```text
GET /cv/drafts/<draft_id>/export.docx
GET /cv/drafts/<draft_id>/export.pdf
```

In the API docs, each download endpoint returns a file response. Exports use the same structured
CV content and a consistent one-column layout. PDF export embeds Unicode fonts so names and other
text in Latin, Thai, Myanmar, Devanagari, Chinese, Japanese, and Korean scripts stay readable.
Edit and preview the tailored CV in the dashboard. The API also accepts edits through
`PUT /cv/drafts/<draft_id>`.

## Phase 9: application tracking

Create a tracked application from the newest confirmed profile and reviewed job. The current match
score and source versions are captured with the record:

```bash
curl -X POST http://127.0.0.1:8000/applications \
  -H "Content-Type: application/json" \
  -d '{"profile_id":"<profile_id>","job_id":"<job_id>","status":"saved"}'
```

List applications with optional `profile_id` or `status` filters using `GET /applications`.
Retrieve a record and its status history using `GET /applications/<application_id>`. Update the
status with `PATCH /applications/<application_id>` and a body such as
`{"status":"applied","note":"Submitted on company website."}`. Supported statuses are `saved`,
`skipped`, `tailored`, `applied`, `interview`, `rejected`, and `offer`.

When marking an application `tailored`, attach its CV draft using `cv_draft_id`; optionally pass
`cv_version` to associate an exact saved version. The linked CV must belong to the same profile
and job. A `tailored` request without a CV draft returns `422` before a match is calculated.
The application stores the match score and profile/job versions from creation, along with
the selected CV draft version.

A second application for the same profile and job returns `409` while an earlier application for
that role is active. A different saved job with the same title and company counts as the same role.
Applications marked `skipped` or `rejected` are closed, so the same role can be tracked again
afterward.

## Phase 10: background batch processing

Batch work uses SAQ and Redis. Start Redis and configure `SAQ_REDIS_URL` in `.env`:

```bash
docker run --name cv-tailor-redis -p 6379:6379 -d redis:7-alpine
```

In a second terminal, start the worker; keep the API running in another terminal:

```bash
uv run --env-file .env python -m saq app.batches.worker.settings
uv run --env-file .env uvicorn app.main:app --reload
```

The dashboard uses this endpoint when you extract two or more pasted jobs. Queue multiple job
descriptions for extraction (1–25 descriptions, each 20–40,000 characters):

```bash
curl -X POST http://127.0.0.1:8000/batches/job-extractions \
  -H "Content-Type: application/json" \
  -d '{"descriptions":["Paste the first complete job description here.","Paste another complete job description here."]}'
```

After confirming the resulting job versions, queue tailored CV drafts for one confirmed profile.
The confirmed profile must include a full name:

```bash
curl -X POST http://127.0.0.1:8000/batches/cv-drafts \
  -H "Content-Type: application/json" \
  -d '{"profile_id":"<profile_id>","job_ids":["<reviewed_job_id_1>","<reviewed_job_id_2>"]}'
```

Both submissions return a `batch_id` and per-item IDs. Poll `GET /batches/<batch_id>` to see
queued, running, completed, and failed counts, plus each item's attempts and resulting `job_id` or
`draft_id`. Each CV draft item calculates a fresh match first; as with single drafts, a low score or
an eligibility warning does not block drafting. An item that fails, for example because the model
provider is unavailable, is reported as failed without stopping the rest of the batch. A retried
item reuses a job or draft it has already saved instead of creating a duplicate.

Descriptions and profile/job references are stored in SQLite. SAQ receives only each batch item ID;
it does not receive pasted job text or CV contents. Worker concurrency defaults to 3, each item has
a 600-second timeout, and SAQ retries failures twice with backoff. These settings can be changed
with `BATCH_WORKER_CONCURRENCY`, `BATCH_ITEM_TIMEOUT_SECONDS`, and `BATCH_MAX_RETRIES`.
Submissions return `503` when Redis is unavailable; inspect the returned batch ID because items
accepted before a queue failure may still process. Batch work is not run synchronously as a fallback.

## Phase 11: LLM usage records

Every model request for profile extraction, job extraction, match scoring, CV drafting, and claim
verification records its operation, requested/returned model, provider-reported input/output tokens,
latency, success/error outcome, and error type in SQLite. Prompts, CV/job text, and model responses
are not copied into usage records. Schema-correction retries are recorded as separate model calls.

Cost is estimated only when both provider-specific rates are configured in USD per million tokens:

```dotenv
LLM_INPUT_COST_PER_1M_TOKENS_USD=
LLM_OUTPUT_COST_PER_1M_TOKENS_USD=
```

Set these from the pricing for your configured provider/model. Blank or invalid rates leave cost
unavailable rather than assuming a price, and they do not block model calls. Query totals,
per-operation/model breakdowns, and recent call records:

```text
GET /usage
GET /usage?since=2026-12-01T00:00:00%2B00:00&until=2026-12-31T23:59:59%2B00:00&limit=100
```

`priced_calls` and `token_usage_calls` show how many records had complete cost rates or reported
token counts, so the aggregate totals' coverage is visible.

## Checks

```bash
uv run ruff check
uv run ruff format --check
uv run pyright
docker compose config --quiet
docker compose build
```

GitHub Actions runs the Python checks, API route smoke check, package build, and Docker Compose
configuration/image build on pushes and pull requests.

## License

Apache-2.0. See [LICENSE](LICENSE).


