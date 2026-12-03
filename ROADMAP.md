# Roadmap: custom document chatbot

Goal: an internal chatbot that answers from the company's own documents and data,
built on free, open-source parts that we run ourselves. Each phase ends with something
that works, is tested and committed. Details on how to run things are in
[pipeline/README.md](pipeline/README.md).

## Phase 0. Baseline
- [ ] Run the Open WebUI chat app (main [README](README.md), steps 1 to 10)
- [ ] Collect real company documents in `company-docs/`
- [ ] Write `eval/questions.csv`: 50+ real staff questions with the correct answer and the source document

Done when: the chat app runs and the question list exists.

## Phase 1. Project skeleton
- [x] `pipeline/` Python project (uv, ruff, pytest) with the `companyai` command
- [x] PostgreSQL 18 + pgvector, Qdrant 1.20 and SeaweedFS (S3 API) in `pipeline/compose.yaml`, ports on 127.0.0.1 only
- [x] Settings from `.env`, secrets required, never printed
- [x] `companyai init` (creates the storage bucket) and `companyai check`
- [x] Unit tests, integration tests, GitHub Actions running both against the real containers
- [x] `CLAUDE.md`, `ROADMAP.md`, `Makefile`
- [ ] Verified on the company PC: `check` shows three `[ OK ]` lines

Done when: `docker compose run --rm pipeline check` shows three `[ OK ]` lines.

## Phase 2. Ingestion v1
- [ ] Document registry table in PostgreSQL (path, hash, type, department, status)
- [ ] Parse PDF, DOCX, XLSX; OCR for scanned PDFs
- [ ] Upload originals to S3
- [ ] Chunk with page numbers and headings kept
- [ ] Embed (multilingual model) and store in Qdrant with metadata
- [ ] Re-runs skip unchanged files; deleted files are removed
- [ ] `companyai ingest` and `companyai search "question"`

Done when: every document is indexed and `search` returns the right passages for most of the Phase 0 questions.

## Phase 3. Measure retrieval
- [ ] `companyai eval`: is the correct source in the top 5? (hit rate, MRR)
- [ ] Hybrid search (keyword + vector)
- [ ] Reranker
- [ ] Results logged in MLflow

Done when: a baseline score and a better score after the reranker.

## Phase 4. RAG API
- [ ] FastAPI with an OpenAI-compatible `/v1/chat/completions` (streaming)
- [ ] Answers cite sources; says "not found in our documents" when it isn't there
- [ ] Department-based access filter
- [ ] Open WebUI uses this API as a model

Done when: staff ask in Open WebUI and the answers come from this API with sources.

## Phase 5. Live business data
- [ ] Tables for projects, units, prices, payment plans
- [ ] Loader from the Excel files or CRM export
- [ ] Text-to-SQL through a read-only database user
- [ ] Router: price and inventory questions go to SQL, policy questions to documents

Done when: price questions are answered from the database, not from old PDFs.

## Phase 6. Feedback logging
- [ ] Log question, answer, sources, model, latency, thumbs up/down
- [ ] Report of unanswered and disliked questions

Done when: you can list last week's 20 worst answers.

## Phase 7. Machine learning
- [ ] Intent classifier (replaces the LLM router)
- [ ] Fine-tuned embedding model and reranker on logged questions
- [ ] MLflow model registry; promote a model only if the eval score goes up

Done when: a fine-tuned model beats the baseline on the eval set.

## Phase 8. Scale
- [ ] PySpark ingestion, only if the document volume needs it
- [ ] Helm charts; Kubernetes (k3s on an office server, or EKS)
- [ ] vLLM on GPU for the chat model
- [ ] Nightly ingestion CronJob, monitoring, backups

Done when: `helm install` brings up the stack and ingestion runs every night unattended.
