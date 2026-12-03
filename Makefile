# Shortcuts for developers (Mac, Linux, WSL). On Windows without make, use the
# plain commands in pipeline/README.md > Commands; they do the same thing.

COMPOSE := docker compose -f docker-compose.yml -f pipeline/compose.yaml
UV := cd pipeline && uv run

.PHONY: help up down ps logs build init check questions test test-integration lint format

help:
	@echo "make up                start the chat app and the pipeline services"
	@echo "make down              stop everything (data is kept)"
	@echo "make ps                status of every service"
	@echo "make logs s=qdrant     follow the logs of one service"
	@echo "make build             rebuild the pipeline image after code changes"
	@echo "make init              create the storage bucket (safe to repeat)"
	@echo "make check             check PostgreSQL, Qdrant and S3 storage"
	@echo "make questions         check the test set (eval/questions.csv)"
	@echo "make test              unit tests (no services needed)"
	@echo "make test-integration  integration tests (services must be running)"
	@echo "make lint              lint and format check"
	@echo "make format            format the code"

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f $(s)

build:
	$(COMPOSE) build pipeline

init:
	$(COMPOSE) run --rm pipeline init

check:
	$(COMPOSE) run --rm pipeline check

questions:
	$(UV) companyai questions

test:
	$(UV) pytest

test-integration:
	$(UV) pytest -m integration

lint:
	$(UV) ruff check . && $(UV) ruff format --check .

format:
	$(UV) ruff check --fix . && $(UV) ruff format .
