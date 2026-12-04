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
   Docling, SQLite (hybrid keyword + embedding search), Ollama, and its own chat screen
   (`companyai serve`: FastAPI + one plain HTML/JS page in `static/`). It reads what the QS
   platform (qs.dbotrealty.tech; its own private repository) takes: .xlsx/.csv workbooks.
   It replaces the Open WebUI app at step 5. Plan: `ROADMAP.md`.
   Guide: `pipeline/README.md`. Test set: `eval/` (`companyai questions`).

**Current focus: the document chatbot. Steps 1-3 done (search 54/54 in the top 5 on the
laptop; answers 83% correct, 11/11 not-in-docs refused in CI). The chat screen, summaries,
clean text and uploads are built (steps 4-5, tested with stand-in models); next: the owner
tries `companyai serve --sample` on the laptop, then real documents and `eval/questions.csv`.** The Open WebUI chat app stays working as the fallback. Update this line and the
checkboxes in `ROADMAP.md` when a step is finished.

## Pipeline conventions

- Python 3.12+, uv (lock file committed), ruff (line length 110), pytest.
- Runs natively on Windows: no Docker, no database server. The index is one SQLite file
  (`data/companyai/index.db`, FTS5 keyword index + embeddings compared with numpy).
- Layout: `pipeline/src/companyai/`: `config.py` settings, `parsing.py` (Docling -> Blocks),
  `chunking.py`, `embedding.py` (Ollama bge-m3), `index.py` (SQLite, hybrid search),
  `ingest.py`, `answer.py` (answers, streaming, checks), `summary.py`, `web.py` + `static/`
  (chat screen), `evalset.py` (test set + scoring), `cli.py` typer app. Tests in `pipeline/tests/`.
- The QS repository's workbooks are private company data: use them only to test locally,
  never copy them into this public repository.
- Settings: environment variables prefixed `COMPANYAI_` (never clash with the chat app's
  `.env` names), also read from the repository-root `.env`. Relative paths are relative
  to the repository root.
- Every command takes `--sample` for the practice set in `eval/sample/` (own index).
- Pin Python packages that are brand new (Docling is pinned); avoid releases younger than
  about two weeks.
- Every new command gets unit tests (fake embedder in `conftest.py`, fake parser). Anything
  using real models or Ollama gets an integration test marked `@pytest.mark.integration`.
- CI: `.github/workflows/pipeline.yml`: lint + unit tests; then real Docling + Ollama bge-m3:
  integration tests, `ingest --sample`, `eval --sample`.

## Commands

```
cd pipeline && uv sync                        # dev environment
cd pipeline && uv run pytest                  # unit tests
cd pipeline && uv run pytest -m integration   # needs Ollama with bge-m3; downloads Docling models
cd pipeline && uv run ruff check . && uv run ruff format --check .
cd pipeline && uv run companyai ingest --sample && uv run companyai eval --sample
```

`make help` lists the same shortcuts (Mac, Linux, WSL).

## Rules

- Never commit `.env`, anything in `company-docs/` or `eval/questions.csv` (all git-ignored;
  the repository is public).
- Keep the chat-app track working.
- Ask before deleting Docker volumes; they hold the company's data.
- Do not copy Anthropic's Claude skills into `skills/` (licence); write original ones.
- Branding: DBOT colours and logo live in `theme/` (custom.css + PNGs mounted at
  `/static/brand/`; setup.py sets `theme/icon.png` as the assistants' picture). Add DBOT
  branding freely, but don't remove or replace Open WebUI's own name/logo/favicon unless the
  owner confirms 50 users or fewer in any 30 days, or an Open WebUI enterprise licence.
