# CV Tailor

CV Tailor turns a CV and a pasted job into an explainable match and an editable CV. You confirm the extracted profile, see why a job matches, edit the tailored CV, and download Word or PDF.

## Setup

```bash
uv sync
```

Copy `.env.example` to `.env` when a later phase needs the model or the database. Uploaded CVs are stored under `UPLOAD_DIR` (`data/uploads` by default) and are not committed.

## Run

```bash
uv run uvicorn app.main:app --reload
```

The API list is at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). The same list as a document is at [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc).

`POST /profile/upload` accepts one PDF or DOCX file. The type is taken from the bytes, not the filename. A PDF must be 1 to 4 pages and unlocked. Files over 15 MB are rejected. The response is the new profile id, the page count (`null` for DOCX), and the extracted text (capped at 20,000 characters).

```bash
curl -F "file=@cv.pdf" http://127.0.0.1:8000/profile/upload
```

## Checks

```bash
uv run ruff check
uv run ruff format --check
uv run pyright
```

## License

Apache-2.0. See [LICENSE](LICENSE).


