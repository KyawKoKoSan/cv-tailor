# CV Tailor

CV Tailor turns a CV and a pasted job into an explainable match and an editable CV. You confirm the extracted profile, see why a job matches, edit the tailored CV, and download Word or PDF.

This repository is the project skeleton: Python 3.12, uv, ruff, and pyright.

## Setup

```bash
uv sync
```

Copy `.env.example` to `.env` when a later phase needs the model or the database.

## Checks

```bash
uv run ruff check
uv run ruff format --check
uv run pyright
```


