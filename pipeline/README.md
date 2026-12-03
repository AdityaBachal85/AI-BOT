# Document pipeline (developer track)

This folder is the document chatbot that answers only from company documents.
See [ROADMAP.md](../ROADMAP.md) for the design and the steps. The chat app in the main
[README](../README.md) keeps working on its own while this is being built.

**Step 1, the test set,** needs no services: see [eval/README.md](../eval/README.md) and
run `uv run companyai questions` in this folder.

**The project skeleton** added the storage services and a small command line tool that
checks them (Qdrant and SeaweedFS are removed in step 2; PostgreSQL stays):

| Service | What it stores | Image | Address on your PC |
|---|---|---|---|
| PostgreSQL + pgvector | Prices, inventory, document registry, chat logs | `pgvector/pgvector:0.8.7-pg18` | `localhost:5432` |
| Qdrant | Document chunks as vectors, for search | `qdrant/qdrant:v1.20.2` | http://localhost:6333/dashboard |
| SeaweedFS (S3 API) | Original files (PDF, Word, Excel) | `chrislusf/seaweedfs:4.54` | `localhost:8333` |
| `pipeline` | The `companyai` tool (Python 3.12) | built from `pipeline/Dockerfile` | runs on demand |

All three only listen on this PC (`127.0.0.1`), not on the office network.
SeaweedFS speaks the same S3 API as AWS, so moving to AWS S3 later is a settings change.
(MinIO is no longer distributed as a Docker image, so it isn't used.)

## Turn it on

Run these in the repository folder (where `docker-compose.yml` is).

**1. Add the pipeline settings to `.env`.** If your `.env` was made before this step,
copy section 6 from the bottom of `.env.example` to the end of `.env`. Then remove the
`#` in front of the two `COMPOSE_` lines, so the section starts like this:

```
COMPOSE_PATH_SEPARATOR=,
COMPOSE_FILE=docker-compose.yml,pipeline/compose.yaml
PIPELINE_DB_PASSWORD=
QDRANT_API_KEY=
S3_ACCESS_KEY=
S3_SECRET_KEY=
```

The two `COMPOSE_` lines tell `docker compose` to load `pipeline/compose.yaml` together
with the main file, so every normal command (`up`, `down`, `logs`) includes the pipeline.
To turn the pipeline off again, put the `#` back.

**2. Fill in the four secrets** with different random values, letters and digits only.
Run this once per secret and paste the result:

```powershell
# Windows PowerShell
[guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
```
```sh
# Mac / Linux
openssl rand -hex 24
```

**3. Start everything:**

```
docker compose up -d
```

**4. Create the storage bucket and check every service:**

```
docker compose run --rm pipeline init
docker compose run --rm pipeline check
```

Expected:

```
[ OK ] PostgreSQL  postgres:5432  version 18.x
[ OK ] Qdrant      http://qdrant:6333  version 1.20.2, 0 collection(s)
[ OK ] S3 storage  http://seaweedfs:8333  bucket 'company-docs' ready

All services are ready.
```

The first `run` builds the `pipeline` image (a few minutes). After you change code in
`pipeline/`, rebuild it with `docker compose build pipeline`.

## Commands

| Task | Command | With `make` (Mac, Linux, WSL) |
|---|---|---|
| Start everything | `docker compose up -d` | `make up` |
| Check the services | `docker compose run --rm pipeline check` | `make check` |
| Create bucket (safe to repeat) | `docker compose run --rm pipeline init` | `make init` |
| Check the test set | `cd pipeline` then `uv run companyai questions` | `make questions` |
| Rebuild after code changes | `docker compose build pipeline` | `make build` |
| Service status | `docker compose ps` | `make ps` |
| Logs of one service | `docker compose logs -f qdrant` | `make logs s=qdrant` |
| Unit tests | `cd pipeline` then `uv run pytest` | `make test` |
| Integration tests (services running) | `cd pipeline` then `uv run pytest -m integration` | `make test-integration` |
| Lint and format check | `cd pipeline` then `uv run ruff check . && uv run ruff format --check .` | `make lint` |
| Stop everything (data is kept) | `docker compose down` | `make down` |

## Developing on your PC (optional)

You can run everything through Docker as above. For editing code with fast feedback,
install [uv](https://docs.astral.sh/uv/getting-started/installation/), then:

```
cd pipeline
uv sync
uv run companyai check
```

Outside Docker, the tool reads the `.env` in the repository root and reaches the
services on `localhost`. If you changed a port (`PIPELINE_DB_PORT`, `QDRANT_PORT`,
`S3_PORT` in `.env`), it follows automatically.

On Windows, `make` isn't installed. Use the plain commands from the table, or work
inside WSL (Ubuntu), which Docker Desktop already uses. WSL is recommended from Phase 2
on, because document parsing and PySpark are easier on Linux.

## Layout

```
pipeline/
  compose.yaml          storage services + the pipeline tool container
  Dockerfile            image for the companyai tool
  pyproject.toml        Python project (uv), dependencies, pytest and ruff settings
  uv.lock               exact dependency versions
  src/companyai/
    config.py           settings from environment variables and .env
    stores.py           clients for PostgreSQL, Qdrant and S3
    checks.py           health checks and init
    evalset.py          the test set: reading, checking, scoring search results
    cli.py              the companyai command
  tests/                unit tests; integration tests are marked "integration"
```

## Troubleshooting

| Message | Fix |
|---|---|
| `required variable PIPELINE_DB_PASSWORD is missing a value` | The four secrets in `.env` are empty. See step 2. |
| `no such service: pipeline` | `COMPOSE_FILE` isn't in `.env`, or it's misspelled. See step 1. |
| `Bind for 127.0.0.1:5432 failed: port is already allocated` | Another PostgreSQL runs on this PC. Add `PIPELINE_DB_PORT=5433` to `.env`. Same for `QDRANT_PORT` and `S3_PORT`. |
| `[FAIL] PostgreSQL ... password authentication failed` | The password was changed after the database was created. Put the old one back, or delete the data: `docker compose down` then `docker volume rm company-ai_pipeline-postgres`. **This deletes the database.** |
| `[FAIL] Qdrant ... 401` / `Unauthorized` | `QDRANT_API_KEY` doesn't match the running container. Run `docker compose up -d` to apply the new value. |
| `[FAIL] S3 storage ... InvalidAccessKeyId` / `SignatureDoesNotMatch` | Same for `S3_ACCESS_KEY` / `S3_SECRET_KEY`: run `docker compose up -d`. |
| `[FAIL] S3 storage ... bucket 'company-docs' missing` | Run `docker compose run --rm pipeline init`. |
| A service shows `unhealthy` in `docker compose ps` | `docker compose logs <service>` and send the output to Claude. |
