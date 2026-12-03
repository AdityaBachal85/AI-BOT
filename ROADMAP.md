# Roadmap: document chatbot

Goal: an internal chatbot that answers **only from the company's documents**, with the
source shown, and can summarize documents and extract text and fields from them.
Everything is free, open source and runs on company machines.

The Open WebUI chat app in the main [README](README.md) keeps working while this is
built, and is replaced by it at step 5. How to run things: [pipeline/README.md](pipeline/README.md).

## Design

```
Documents ─► Read (Docling) ─► Split by heading ─► Index (PostgreSQL + pgvector)
Question  ─► Search (meaning + keyword) ─► Re-rank ─► Gate ─► Answer with [file, page]
```

| Part | Choice |
|---|---|
| Reading documents | Docling: PDF, Word, PowerPoint, Excel, scans (OCR), tables kept |
| Search | bge-m3 embeddings (multilingual) + PostgreSQL full-text keyword search, combined |
| Re-ranking | bge-reranker-v2-m3: best 5 of the top 30 |
| Database | PostgreSQL + pgvector only: text, index, users, permissions, logs |
| Model | Ollama (gemma4 / qwen3.5) on the laptop; vLLM on a GPU server later |
| Chat screen | Chainlit: login, chat, sources shown |

Documents only, enforced in four layers: (1) weak search match: reply "not in the
documents" without calling the model; (2) strict prompt, temperature 0; (3) every
citation must point at a supplied excerpt; (4) excerpts shown with each answer.

## Done before: project skeleton
- [x] `pipeline/` Python project (uv, ruff, pytest) with the `companyai` command
- [x] PostgreSQL 18 + pgvector in `pipeline/compose.yaml` (also Qdrant and SeaweedFS, removed in step 2)
- [x] Settings from `.env`, secrets never printed; `companyai init`, `companyai check`
- [x] Unit and integration tests in GitHub Actions against real containers

## Step 1. Test set
- [x] File format, example and guide: [eval/README.md](eval/README.md)
- [x] `companyai questions` checks the file against `company-docs/`
- [x] Retrieval scoring (correct source in top 5, MRR), ready for step 2
- [ ] Company documents collected in `company-docs/`
- [ ] `eval/questions.csv`: 50+ `answer` and 10+ `not-in-docs` questions from real staff

Done when: `companyai questions` shows no `[FAIL]` and no `[WARN]` lines.

## Step 2. Read and search
- [ ] Remove Qdrant and SeaweedFS; PostgreSQL + pgvector holds everything
- [ ] Docling parsing with OCR and tables; split by heading (~600 words) with file and page kept
- [ ] bge-m3 embeddings through Ollama, plus keyword search, combined
- [ ] Re-ranker
- [ ] Re-runs skip unchanged files (content fingerprint); deleted files are removed
- [ ] `companyai ingest`, `companyai search "question"`, `companyai eval`

Done when: the correct passage is in the top 5 for at least 90% of the `answer` questions.

## Step 3. Answers with citations
- [ ] Answer gate: threshold tuned on the test set
- [ ] Strict prompt, temperature 0, `[file, page]` citations, citation check
- [ ] `companyai ask "question"`; `eval` also scores answers and refusals

Done when: every `not-in-docs` question is refused and at least 90% of answers are correct.

## Step 4. Summaries and extraction
- [ ] Summaries made once when a document is added (section by section, then combined) and saved
- [ ] Clean text of any document, viewable and downloadable
- [ ] Field extraction to a fixed form (e.g. lease: parties, dates, rent, deposit, area, lock-in), export to Excel

Done when: summary questions in the test set contain all their must-have points.

## Step 5. Chat screen
- [ ] Chainlit app: login, chat, sources and excerpts shown, summary and extraction buttons
- [ ] Department permissions applied inside the search
- [ ] Thumbs up/down and every question, answer and source logged in PostgreSQL

Done when: staff use it instead of the Open WebUI app.

## Step 6. Company server
- [ ] One server with a 24 GB NVIDIA GPU; larger model; vLLM instead of Ollama
- [ ] Nightly document sync, backups, monitoring

Done when: 10+ people use it at the same time with answers in a few seconds.

## Later, only if needed
- Live prices and inventory from a database (questions answered by SQL, not old PDFs)
- Fine-tuning the embedding model or re-ranker on logged questions
