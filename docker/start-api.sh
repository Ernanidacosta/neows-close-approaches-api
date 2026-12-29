#!/bin/sh
# Aplica as migrations pendentes e sobe a API.
# PORT é injetada por plataformas como o Render; localmente o padrão é 8000.
set -eu

alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers
