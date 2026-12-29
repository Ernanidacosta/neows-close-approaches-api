.DEFAULT_GOAL := help
START ?=
END ?=
COLLECT_ARGS := $(if $(START),--start $(START)) $(if $(END),--end $(END))

.PHONY: help install lint format test up down logs collect

help: ## Lista os comandos disponíveis
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-10s %s\n", $$1, $$2}'

install: ## Instala dependências (inclui dev) com uv
	uv sync

lint: ## Verifica lint e formatação
	uv run ruff check .
	uv run ruff format --check .

format: ## Corrige lint e formata o código
	uv run ruff check --fix .
	uv run ruff format .

test: ## Roda os testes (sobe o PostgreSQL do compose para os de integração)
	docker compose up -d --wait db
	uv run pytest

up: ## Sobe banco e API (build incluso)
	docker compose up -d --build --wait

down: ## Derruba os containers (mantém o volume de dados)
	docker compose down

logs: ## Acompanha os logs da API
	docker compose logs -f api

collect: ## Coleta dados da NASA. Ex.: make collect START=2026-12-29 END=2026-12-30
	docker compose run --rm collector collect $(COLLECT_ARGS)
