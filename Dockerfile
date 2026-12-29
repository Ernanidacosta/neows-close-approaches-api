# syntax=docker/dockerfile:1

# ---- build: resolve dependências travadas no uv.lock em um virtualenv ----
FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# ---- runtime: apenas Python + venv + código, usuário sem privilégios ----
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
# --chmod garante o bit de execução independentemente do modo do arquivo no checkout.
COPY --chmod=755 docker/start-api.sh /usr/local/bin/start-api

USER app
EXPOSE 8000

# Lê PORT em tempo de execução (mesma regra do start-api: padrão 8000).
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8000'), timeout=2)"]

CMD ["start-api"]
