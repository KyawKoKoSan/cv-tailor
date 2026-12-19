FROM ghcr.io/astral-sh/uv:0.9.3 AS uv

FROM python:3.12-slim

COPY --from=uv /uv /uvx /bin/

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app

RUN groupadd --system --gid 10001 cvtailor \
    && useradd --uid 10001 --gid cvtailor --home-dir /app --no-create-home \
        --shell /usr/sbin/nologin cvtailor \
    && mkdir -p /data/uploads \
    && chown -R cvtailor:cvtailor /app /data

USER cvtailor

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
