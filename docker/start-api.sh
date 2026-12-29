#!/bin/sh
# Aplica as migrations pendentes e sobe a API.
set -eu

alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers
