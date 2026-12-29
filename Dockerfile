# syntax=docker/dockerfile:1
# FinAlly: single container serving the FastAPI backend and the static Next.js frontend on :8000.

# ---------------------------------------------------------------------------
# Stage 1: build the Next.js static export (frontend/out)
# ---------------------------------------------------------------------------
FROM node:22-slim AS frontend

WORKDIR /frontend
ENV NEXT_TELEMETRY_DISABLED=1

# Dependency manifests first so `npm install` is cached until they change.
COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

COPY frontend/ ./
RUN npm run build && test -f out/index.html


# ---------------------------------------------------------------------------
# Stage 2: Python runtime with uv
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Install third-party dependencies only (cached until pyproject/lock change).
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Then the backend source and the project itself.
COPY backend/ ./
RUN uv sync --frozen --no-dev

# Static frontend served by FastAPI at /.
COPY --from=frontend /frontend/out /app/static

# Non-root user; /app/db is the volume mount point for SQLite.
# A fresh named volume inherits this directory's ownership.
RUN useradd --system --uid 1000 --create-home finally \
    && mkdir -p /app/db \
    && chown -R finally:finally /app/db

ENV PATH="/app/.venv/bin:$PATH" \
    DB_PATH=/app/db/finally.db \
    STATIC_DIR=/app/static

USER finally
EXPOSE 8000
VOLUME ["/app/db"]

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
