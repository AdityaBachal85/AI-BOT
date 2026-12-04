# Document chatbot (developer track)

The chatbot that answers only from company documents. See [ROADMAP.md](../ROADMAP.md)
for the design and the steps. The Open WebUI chat app in the main [README](../README.md)
keeps working on its own while this is being built.

It **reads** the documents, **searches** them, **answers** questions from them with sources,
and **summarizes** them, in a chat screen in the browser (or from PowerShell). It reads what
the QS platform takes (Excel workbooks and CSV: sales MIS, budgets, MEP budgets, TDD
sheets) and the usual office files: PDF (also scanned), Word and PowerPoint.

Everything runs on your PC: no Docker, no database server, no internet after the first
downloads. The search index is one file, `data\companyai\index.db`.

## What it uses

| Part | What it does |
|---|---|
| [Docling](https://github.com/docling-project/docling) | Reads PDF (also scanned pages, with OCR), Word, Excel and PowerPoint, keeping headings, tables and page numbers |
| bge-m3 in Ollama | Turns text into numbers that capture its meaning, for "meaning search"; understands English, Hindi, Marathi and more |
| SQLite (built into Python) | Stores the passages, a keyword index and the meaning vectors in one file |
| Chat model in Ollama (default `gemma4:e2b`) | Writes the answer from the passages found |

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

## The chat screen

```powershell
cd $HOME\Documents\AI-BOT\pipeline
uv run companyai serve --sample     # the practice documents
uv run companyai serve              # your documents (company-docs)
```

The browser opens at http://127.0.0.1:8000. Leave the PowerShell window open while you use
it; Ctrl+C stops it.

- **Ask** in the box at the bottom. The answer appears word by word, with numbered sources;
  click a number or a source to open the file (PDFs open at the page). "Passages read" shows
  what the model was given. 👍/👎 are saved with every question in `data\companyai\chat-log.db`.
- **The library** on the left lists every document. Click one to:
  - **Summary**: made once (from under a minute to several minutes on a laptop) and saved,
    so it opens at once afterwards. `uv run companyai summarize --all` makes them all ahead.
  - **Full text** and **Download text**: the text as the chatbot read it, tables as rows.
  - **Ask about this document**: questions then search only that document.
  - **Open original**.
- **Add documents** (or drop files on the page): Excel (.xlsx, .xlsm, .xls), CSV, PDF, Word,
  PowerPoint, text and images. They are saved in `company-docs\Uploaded` and read in the
  background; the chat keeps working meanwhile. **Update** reads files you copied into
  `company-docs` yourself. (Off for the practice set.)

Why it is quick: the index, the search vectors and both models are loaded once when it
starts and stay loaded; a question costs one search (milliseconds) and one model call, and
you see the answer while it is written. On a laptop without a graphics card the model still
needs 10-40 s to read the passages before the first word; a graphics card (step 6) makes
that a few seconds.

To let colleagues use it from their PCs: `uv run companyai serve --host 0.0.0.0`, then they
open `http://<this PC's address>:8000` (find the address with `ipconfig`). There is no login
yet, so do this only on the office network.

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

## Answers

```powershell
uv run companyai ask "how much notice must the tower a tenant give" --sample
uv run companyai ask "what is the repo rate" --sample
```

The answer cites its sources as [1], [2]; the list under it says which file and page each
number is. `--passages` also shows the passages the model read.

How "documents only" is enforced:

1. The model gets only the 5 passages found, numbered, with strict rules: use only them,
   cite every fact, reply `NOT_FOUND` if they don't hold the answer. Temperature 0.
2. An answer with no citation, or citing a passage it wasn't given, is thrown away and
   the reply is "I couldn't find this in the documents."
3. Optional gate (`COMPANYAI_MIN_RELEVANCE`): if no passage is similar enough to the
   question, the reply is "not in the documents" without asking the model at all.

To measure answers on the whole test set (slow: every question goes to the model, about
10-60 seconds each on a laptop):

```powershell
uv run companyai eval --answers --sample
uv run companyai eval --answers --sample --quick   # only every 4th question: 4 times faster
```

It lists the questions answered although they are not in the documents (the most serious
mistake), the ones refused although they are, and answers whose expected facts weren't
found, and writes every answer to `data\companyai\sample-answers.csv` (`answers.csv` for
your own documents) to read in Excel. The automatic check looks for the expected numbers
and names; read the file to judge the wording.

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
| The chat screen | `uv run companyai serve` | `make serve` |
| Answer a question, with sources | `uv run companyai ask "question"` | `make ask q="question"` |
| Summarize a document (saved) | `uv run companyai summarize "file name"` or `--all` | |
| Measure search on the test set | `uv run companyai eval` | `make eval` |
| Measure search and answers | `uv run companyai eval --answers` | `make eval-answers` |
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
| `COMPANYAI_CHAT_MODEL` | `gemma4:e2b` (the model that writes answers) |
| `COMPANYAI_CONTEXT_LENGTH` | `8192` (tokens the model reads at once) |
| `COMPANYAI_MIN_RELEVANCE` | `0` (gate off; see Answers) |
| `COMPANYAI_COMPANY_NAME` | `our company` (named in the model's instructions) |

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
    answer.py       answers from the passages, with citations and checks (also streamed)
    summary.py      summaries and clean text of whole documents
    web.py          the chat screen's server; static/ holds its page (HTML, CSS, JS)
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
| `The chat model is not installed` | `ollama pull gemma4:e2b`, or set `COMPANYAI_CHAT_MODEL` to a model you have (`ollama list`). |
| An answer takes over a minute | Normal for the first question (the model loads). After that, 10-40 s on a laptop without a graphics card. |
| `serve` says the address is already in use | Another copy is running (close its window), or use another port: `uv run companyai serve --port 8001`. |
| A workbook is `[FAIL]` | Open it in Excel and save it again as .xlsx; send the message to Claude if it still fails. Workbooks with a broken print area are repaired automatically. |
| `[FAIL] something.pdf: ...` during ingest | The file couldn't be read. Open it to check it isn't damaged or password-protected, and send the message to Claude. |
| Ingest stops while downloading models | Check the internet connection and run it again; it continues where it stopped. |
| `uv sync` fails on Windows with a long-path error | Move the repository to a shorter path, e.g. `C:\AI-BOT`. |
