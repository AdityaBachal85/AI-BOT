# Document chatbot (developer track)

The chatbot that answers only from company documents. See [ROADMAP.md](../ROADMAP.md)
for the design and the steps. The Open WebUI chat app in the main [README](../README.md)
keeps working on its own while this is being built.

So far (steps 1 and 2) it can **read** the documents and **search** them: for any
question it finds the passages that hold the answer, and it measures how often it gets
that right on the test set. Answers written by the AI model come in step 3.

Everything runs on your PC: no Docker, no database server, no internet after the first
downloads. The search index is one file, `data\companyai\index.db`.

## What it uses

| Part | What it does |
|---|---|
| [Docling](https://github.com/docling-project/docling) | Reads PDF (also scanned pages, with OCR), Word, Excel and PowerPoint, keeping headings, tables and page numbers |
| bge-m3 in Ollama | Turns text into numbers that capture its meaning, for "meaning search"; understands English, Hindi, Marathi and more |
| SQLite (built into Python) | Stores the passages, a keyword index and the meaning vectors in one file |

A search runs both a keyword search and a meaning search and merges the results: keywords
catch exact things (unit numbers, names, clause numbers), meaning catches questions
worded differently from the document.

## One-time setup (Windows)

You need the Ollama app (already installed for the chat app) and uv (installed by
`start-windows.ps1`; otherwise see below). In PowerShell:

```powershell
# 1. The meaning-search model (1.2 GB, one time)
ollama pull bge-m3

# 2. The chatbot's Python packages (about 1 GB, one time; takes a few minutes)
cd $HOME\Documents\AI-BOT
git pull
cd pipeline
uv sync

# 3. Check
uv run companyai status
```

`status` should print `[ OK ] Ollama ... model bge-m3`. The line about the index says it
doesn't exist yet; that's expected.

If `uv` is not found: `powershell -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex"`,
then close and reopen PowerShell.

Mac / Linux: the same commands (`cd ~/AI-BOT/pipeline`).

## Try it on the practice set first

`eval/sample/` has six made-up documents and 65 questions about them
(see [eval/README.md](../eval/README.md)). All commands take `--sample` to use them; they
get their own index, so they never mix with your real documents.

```powershell
cd $HOME\Documents\AI-BOT\pipeline
uv run companyai ingest --sample
uv run companyai search "how much notice for tower a" --sample
uv run companyai eval --sample
```

- `ingest` reads every document. **The first time it downloads Docling's reading models
  (a few hundred MB)**; after that it works offline. Expect about 1-3 seconds per PDF page
  on a laptop, longer for scanned pages.
- `search` shows the 5 passages the chatbot would read to answer the question, with
  file and page.
- `eval` asks every test question and reports how often a correct passage is in the top 5
  (and lists the ones that weren't). This is the number every later change must improve.

## Your own documents

```powershell
uv run companyai ingest
uv run companyai search "your question"
uv run companyai eval          # needs eval\questions.csv, see eval/README.md
```

Run `ingest` again whenever documents are added, changed or deleted. Only the changes are
processed: unchanged files are skipped, deleted ones are removed from the index. A file
that can't be read is listed as `[FAIL]` and skipped until it changes.

## Commands

| Task | Command | With `make` (Mac, Linux, WSL) |
|---|---|---|
| Check Ollama and the index | `uv run companyai status` | `make status` |
| Read documents into the index | `uv run companyai ingest` | `make ingest` |
| Show passages for a question | `uv run companyai search "question"` | `make search q="question"` |
| Measure search on the test set | `uv run companyai eval` | `make eval` |
| Check the test set | `uv run companyai questions` | `make questions` |
| Unit tests | `uv run pytest` | `make test` |
| Integration tests (real models) | `uv run pytest -m integration` | `make test-integration` |
| Lint and format check | `uv run ruff check . ; uv run ruff format --check .` | `make lint` |

Run them in the `pipeline` folder. Add `--sample` for the practice set
(`make eval s=--sample`).

## Settings

Defaults work as they are. To change one, add it to the `.env` in the repository folder:

| Setting | Default |
|---|---|
| `COMPANYAI_OLLAMA_URL` | `http://127.0.0.1:11434` |
| `COMPANYAI_EMBED_MODEL` | `bge-m3` (changing it re-reads every document) |
| `COMPANYAI_DOCS_DIR` | `company-docs` |
| `COMPANYAI_INDEX_FILE` | `data/companyai/index.db` |

## Layout

```
pipeline/
  pyproject.toml, uv.lock   Python project and exact package versions
  src/companyai/
    config.py       settings
    parsing.py      Docling -> headings, paragraphs, tables with page numbers
    chunking.py     splits documents into ~350-word passages
    embedding.py    meaning vectors from Ollama (bge-m3)
    index.py        the SQLite index and hybrid search
    ingest.py       brings the index up to date with the folder
    evalset.py      the test set: reading, checking, scoring
    cli.py          the companyai command
  tests/            unit tests; integration tests (real models) are marked "integration"
```

## Troubleshooting

| Message | Fix |
|---|---|
| `Ollama is not reachable` | Start the Ollama app (llama icon near the clock). |
| `The embedding model is not installed` | `ollama pull bge-m3` |
| `No index yet` | Run `uv run companyai ingest` (or `ingest --sample`) first. |
| `[FAIL] something.pdf: ...` during ingest | The file couldn't be read. Open it to check it isn't damaged or password-protected, and send the message to Claude. |
| Ingest stops while downloading models | Check the internet connection and run it again; it continues where it stopped. |
| `uv sync` fails on Windows with a long-path error | Move the repository to a shorter path, e.g. `C:\AI-BOT`. |
