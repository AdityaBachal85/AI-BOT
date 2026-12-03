# Project context for Claude

Internal AI chatbot for a real-estate company. Everything is free and open source and
runs on the company's own machines. No cloud AI services; company documents never leave
the company.

The owner builds this step by step with Claude writing the code. They know Docker,
Kubernetes, PySpark, Databricks, AWS and ML/DL, but those are background only: **prefer
the simplest approach that works**. They work on **Windows**. Give Windows commands first
(PowerShell), Mac/Linux second, and assume nothing is installed unless they say so.

## Two tracks in one repository

1. **Chat app (working today):** Open WebUI v0.12.3 + Ollama 0.40.8 in `docker-compose.yml`.
   `setup/setup.py` configures it through its API: assistants (`assistants/*.md`),
   skills (`skills/*/SKILL.md`), the "Auto" router (`functions/auto.py`) and the
   document library from `company-docs/`. Guide: `README.md`. Non-technical staff use this.
   **Without Docker on Windows:** `start-windows.ps1` runs Open WebUI natively via uv
   (`uvx open-webui@0.12.3`) against the Ollama app, with the same settings from `.env`,
   data in `data/`, theme copied into `data/static` after each start (Open WebUI resets that
   folder on startup), then runs `setup/setup.py`. The owner's 16 GB laptop uses this route.
2. **Document chatbot (being built):** `pipeline/`, the `companyai` Python package.
   Answers only from company documents with citations, plus summaries and extraction:
   Docling, PostgreSQL + pgvector (hybrid search), a re-ranker, Ollama, later a Chainlit
   chat screen. It replaces the Open WebUI app at step 5. Plan: `ROADMAP.md`.
   Guide: `pipeline/README.md`. Test set: `eval/` (`companyai questions`).

**Current focus: the document chatbot, ROADMAP.md step 1 (test set). The tooling is built;
the owner is collecting documents and writing `eval/questions.csv`. Next: step 2 (read and
search).** The Open WebUI chat app stays working as the fallback. Update this line and the
checkboxes in `ROADMAP.md` when a step is finished.

## Pipeline conventions

- Python 3.12+, uv (lock file committed), ruff (line length 110), pytest.
- Layout: `pipeline/src/companyai/` (`config.py` settings, `stores.py` clients,
  `checks.py`, `cli.py` typer app). Tests in `pipeline/tests/`.
- Settings come from environment variables; outside Docker, `config.find_env_file()`
  also reads the repository-root `.env`. Secrets are `SecretStr` and must never be printed.
- Services live in `pipeline/compose.yaml`, loaded with the main file through
  `COMPOSE_FILE` in `.env` (separator `,`). Paths in it are relative to the repo root.
  Required secrets use `${VAR:?message}`, which is why they live in a separate file:
  the chat-app-only setup must keep working without them.
- Publish service ports on `127.0.0.1` only.
- Pin exact image versions; avoid releases younger than about two weeks.
  MinIO is not used (no longer distributed as Docker images); S3 storage is SeaweedFS.
- Every new command gets unit tests. Anything that talks to a real service gets an
  integration test marked `@pytest.mark.integration`.
- CI: `.github/workflows/pipeline.yml` lints, runs unit tests, then starts the real
  containers and runs `init`, `check` and the integration tests.

## Commands

```
cd pipeline && uv sync                     # dev environment
cd pipeline && uv run pytest               # unit tests
cd pipeline && uv run pytest -m integration  # needs services up
cd pipeline && uv run ruff check . && uv run ruff format --check .
docker compose up -d                       # with COMPOSE_FILE set in .env
docker compose run --rm pipeline check
```

`make help` lists the same shortcuts (Mac, Linux, WSL).

## Rules

- Never commit `.env`, anything in `company-docs/` or `eval/questions.csv` (all git-ignored;
  the repository is public).
- Keep the chat-app track working: changes to `docker-compose.yml` must not require the
  pipeline secrets.
- Ask before deleting Docker volumes; they hold the company's data.
- Do not copy Anthropic's Claude skills into `skills/` (licence); write original ones.
- Branding: DBOT colours and logo live in `theme/` (custom.css + PNGs mounted at
  `/static/brand/`; setup.py sets `theme/icon.png` as the assistants' picture). Add DBOT
  branding freely, but don't remove or replace Open WebUI's own name/logo/favicon unless the
  owner confirms 50 users or fewer in any 30 days, or an Open WebUI enterprise licence.
