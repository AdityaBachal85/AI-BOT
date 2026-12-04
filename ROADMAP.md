# Roadmap: document chatbot

Goal: an internal chatbot that answers **only from the company's documents**, with the
source shown, and can summarize documents and extract text and fields from them.
Everything is free, open source and runs on company machines.

The Open WebUI chat app in the main [README](README.md) keeps working while this is
built, and is replaced by it at step 5. How to run things: [pipeline/README.md](pipeline/README.md).

## Design

```
Documents ─► Read (Docling) ─► Split by heading ─► Index (SQLite file)
Question  ─► Search (meaning + keyword) ─► Re-rank ─► Gate ─► Answer with [file, page]
```

| Part | Choice |
|---|---|
| Reading documents | Docling: PDF, Word, PowerPoint, Excel, scans (OCR), tables kept |
| Search | bge-m3 embeddings (multilingual) + PostgreSQL full-text keyword search, combined |
| Re-ranking | bge-reranker-v2-m3: best 5 of the top 30, added when real documents need it |
| Index | One SQLite file (built into Python): passages, keyword index, embeddings. No server |
| Model | Ollama (gemma4 / qwen3.5) on the laptop; vLLM on a GPU server later |
| Chat screen | Chainlit: login, chat, sources shown |

Documents only, enforced in four layers: (1) weak search match: reply "not in the
documents" without calling the model; (2) strict prompt, temperature 0; (3) every
citation must point at a supplied excerpt; (4) excerpts shown with each answer.

## Done before: project skeleton
- [x] `pipeline/` Python project (uv, ruff, pytest) with the `companyai` command
- [x] Settings from `.env`
- [x] Unit and integration tests in GitHub Actions
- (PostgreSQL, Qdrant and SeaweedFS containers were set up here and removed in step 2:
  Docker was unreliable on the laptop, and one SQLite file does the job without a server.)

## Step 1. Test set
- [x] File format, example and guide: [eval/README.md](eval/README.md)
- [x] `companyai questions` checks the file against `company-docs/`
- [x] Retrieval scoring (correct source in top 5, MRR), ready for step 2
- [ ] Company documents collected in `company-docs/`
- [ ] `eval/questions.csv`: 50+ `answer` and 10+ `not-in-docs` questions from real staff

Done when: `companyai questions` shows no `[FAIL]` and no `[WARN]` lines.

## Step 2. Read and search
- [x] No servers: one SQLite file holds passages, keyword index (FTS5) and embeddings
- [x] Docling parsing with OCR (RapidOCR, English) and tables; ~350-word passages with file, headings and pages
- [x] bge-m3 embeddings through Ollama, plus keyword search, merged (reciprocal rank fusion)
- [x] Re-runs skip unchanged files (content fingerprint); deleted files are removed
- [x] `companyai ingest`, `search`, `eval`, `status`; `--sample` for the practice set
- [x] Practice set: 54/54 found in the top 5, first result right 91% (CI requires 95%)
- [x] Run on the laptop with the practice set: same result (54/54, first result right 91%)
- [ ] Run on the real documents and test set; look at the misses
- [ ] Re-ranker, only if the real test set needs it (the practice set is too small to tell)

Done when: the correct passage is in the top 5 for at least 90% of the real `answer` questions.

## Step 3. Answers with citations
- [x] Answer gate: measured on the practice set; it can't separate the two kinds of question
  (answerable lowest 0.52, not-in-docs highest 0.64), so it stays off. The prompt does the refusing.
- [x] Strict prompt, temperature 0, `[file, page]` citations, citation check
- [x] `companyai ask "question"`; `eval --answers` also scores answers and refusals
- [x] Practice set in CI (gemma4:e2b, CPU): 11/11 not-in-docs refused, 83% correct by the
  automatic check, 2 answers wrongly refused, about 50 s per answer
- [ ] On the laptop with the practice set; then improve to 90% (wrong refusals, counting questions)

Done when: every `not-in-docs` question is refused and at least 90% of answers are correct.

## Step 4. Summaries and extraction
- [x] Summaries made once (whole document, or part by part then combined) and saved; made on
  first request or ahead with `companyai summarize --all`
- [x] Clean text of any document, viewable and downloadable
- [x] Spreadsheets as the QS platform takes them (sales MIS, budgets, MEP, TDD workbooks): sheet
  names kept, header rows found, long decimals rounded, broken print areas repaired
- [ ] Field extraction to a fixed form (e.g. lease: parties, dates, rent, deposit, area, lock-in), export to Excel

Done when: summary questions in the test set contain all their must-have points.

## Step 5. Chat screen
- [x] Chat screen (`companyai serve`; FastAPI and one plain page, no build step, nothing loaded
  from the internet): streamed answers, sources that open the file at the page, passages
  shown, document library with summary, full text, "ask this document only", uploads
- [x] Thumbs up/down and every question, answer and source logged (SQLite, `chat-log.db`)
- [x] Models loaded at start and kept loaded; new documents searchable without a restart
- [ ] Tried on the laptop with the practice set, then with real documents
- [ ] Login (needed before sharing beyond one PC)
- [ ] Department permissions applied inside the search

Done when: staff use it instead of the Open WebUI app.

## Step 6. Company server
- [ ] One server with a 24 GB NVIDIA GPU; larger model; vLLM instead of Ollama
- [ ] Nightly document sync, backups, monitoring

Done when: 10+ people use it at the same time with answers in a few seconds.

## Later, only if needed
- Live prices and inventory from a database (questions answered by SQL, not old PDFs)
- Fine-tuning the embedding model or re-ranker on logged questions
