# Shortcuts for developers (Mac, Linux, WSL). On Windows without make, use the
# plain commands in pipeline/README.md > Commands; they do the same thing.

UV := cd pipeline && uv run

.PHONY: help serve summaries questions ingest search ask eval eval-answers status test test-integration lint format

help:
	@echo "make serve            the chat screen at http://127.0.0.1:8000"
	@echo "make summaries        make the missing document summaries ahead of time"
	@echo "make questions        check the test set (eval/questions.csv)"
	@echo "make ingest           read new and changed documents into the index"
	@echo "make search q=\"...\"   show the passages found for a question"
	@echo "make ask q=\"...\"      answer a question from the documents"
	@echo "make eval             measure search on the test set"
	@echo "make eval-answers     measure search and answers (slow)"
	@echo "make status           check Ollama and the index"
	@echo "make test             unit tests"
	@echo "make test-integration integration tests (Ollama with bge-m3)"
	@echo "make lint             lint and format check"
	@echo "make format           format the code"
	@echo "Add s=--sample to use the practice set, e.g.  make eval s=--sample"

questions:
	$(UV) companyai questions $(s)

ingest:
	$(UV) companyai ingest $(s)

search:
	$(UV) companyai search "$(q)" $(s)

serve:
	$(UV) companyai serve $(s)

summaries:
	$(UV) companyai summarize --all $(s)

ask:
	$(UV) companyai ask "$(q)" $(s)

eval:
	$(UV) companyai eval $(s)

eval-answers:
	$(UV) companyai eval --answers $(s)

status:
	$(UV) companyai status $(s)

test:
	$(UV) pytest

test-integration:
	$(UV) pytest -m integration

lint:
	$(UV) ruff check . && $(UV) ruff format --check .

format:
	$(UV) ruff check --fix . && $(UV) ruff format .
