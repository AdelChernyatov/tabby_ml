# Architecture

This document reflects the repository as it exists now. Planned platform
behavior is called out separately from implemented behavior.

## Runtime Components

### API Service

Paths:

- `app/main.py` - FastAPI application and route registration.
- `app/api/server.py` - Uvicorn launcher used by Docker Compose.
- `app/api/v1/auth.py` - auth routes.
- `app/api/v1/wallet.py` - wallet and ledger routes.
- `app/api/v1/promo.py` - promo redemption and local admin promo routes.
- `app/api/v1/datasets.py` - analyze-only dataset upload route.
- `app/api/v1/training.py` - Celery-backed training task endpoints.

The API service uses FastAPI. It currently exposes:

- `GET /` - returns a JSON message that the API is running.
- `GET /health` - returns a JSON health payload with configured dependency
  hostnames.
- `POST /auth/register` - creates a user, wallet, signup bonus ledger entry,
  and returns a Bearer access token.
- `POST /auth/login` - verifies credentials and returns a Bearer access token.
- `GET /auth/me` - returns the current user from the Bearer token.
- `GET /wallet` - returns the current user's wallet balance.
- `GET /wallet/ledger` - returns the current user's credit ledger.
- `POST /wallet/topup` - adds local test-mode credits idempotently.
- `POST /promo/redeem` - redeems an active, unexpired promo code once per
  user and credits the user's wallet.
- `POST /admin/promo` - creates or updates promo codes while
  `BILLING_TEST_MODE=true`.
- `POST /datasets/analyze` - accepts an authenticated multipart `.csv` or
  `.xlsx` upload, parses it during the request, and returns filename, file
  type, row count, column count, column profiles, target options, and up to 20
  preview rows. The endpoint does not persist the file, selected target, or
  dataset metadata.
- `POST /training/test-task` - enqueues a minimal Celery ping task.
- `POST /training/fake` - enqueues a fake training task with `dataset_id` and
  `target_column`.
- `GET /training/tasks/{task_id}` - returns Celery task status and, when
  complete, the task result or error.

The auth code is split into small backend layers:

- `app/models/user.py` - SQLAlchemy `User` model.
- `app/schemas/auth.py` - request and response schemas.
- `app/repositories/users.py` - user persistence helpers.
- `app/services/auth.py` - registration and login business logic.
- `app/api/deps.py` - `get_current_user` dependency.
- `app/core/security.py` - password hashing and HS256 JWT helpers.

Billing uses the same SQLAlchemy session boundary:

- `app/models/wallet.py` - one integer-credit wallet per user.
- `app/models/ledger_entry.py` - credit/debit history with an idempotency
  constraint on user, operation type, and related entity.
- `app/services/billing.py` - `credit`, `charge`, and `check_balance` logic.

Promo codes are stored and redeemed through the billing boundary:

- `app/models/promo.py` - promo code definitions and per-user redemption
  records.
- `app/repositories/promos.py` - promo lookup, seed upsert, and redemption
  persistence helpers.
- `app/services/promo.py` - active/expiry/redeemed checks and
  `BillingService.credit(..., "promo_bonus", ...)` orchestration.

The API creates the current SQLAlchemy metadata on startup for local MVP
development. Alembic migrations are still planned. The API now connects to
Redis through Celery to enqueue background tasks. It does not yet connect to
MinIO, real training code, paid billing providers, or OpenAI APIs. Dataset
analysis is intentionally request-scoped for the current MVP; future dataset
ingestion should introduce explicit object storage and metadata contracts before
training workers consume uploaded data.

The API configures application logging at startup and writes JSON lines to
standard output. A FastAPI middleware assigns or propagates `X-Request-ID`, adds
the request id to response headers, and records one structured HTTP event per
request with method, path, status, duration, and client host. Uvicorn access
logs are disabled in the Compose launcher to avoid duplicate non-application
request logs.

### Worker Service

Paths:

- `app/workers/celery_app.py` - Celery application configuration.
- `app/workers/tasks.py` - registered Celery tasks.
- `app/worker.py` - legacy placeholder loop, no longer used by Docker Compose.

The Docker Compose `worker` service runs a Celery worker with Redis as the
broker and result backend. Implemented tasks are:

- `worker.ping` - returns a minimal `{"status": "ok"}` payload for queue
  verification.
- `training.fake_train` - sleeps briefly and returns fake model metrics for a
  supplied dataset id and target column.

Real training orchestration, paid billing provider integration, persisted
dataset handoff, artifact handling, and OpenAI Harness integration are not
implemented yet.

The worker shares the same JSON stdout logging configuration. Celery task
lifecycle signals emit structured events for worker readiness, task start, task
finish, task failure, and worker shutdown.

### Settings

Path: `app/config.py`

Settings are defined with `pydantic_settings.BaseSettings` and read from `.env`.
The settings file covers API, PostgreSQL, Redis, Celery, MinIO, and worker
polling configuration, plus auth token settings. The SQLAlchemy database URL is
derived from the PostgreSQL settings unless `DATABASE_URL` is provided directly.
Celery broker and result backend URLs are derived from Redis unless
`CELERY_BROKER_URL` or `CELERY_RESULT_BACKEND` is provided directly.
Billing settings cover the signup bonus amount, whether local test topups are
enabled, and startup promo code seeding through `PROMO_SEED_CODES`.
Logging settings cover the environment label, service role, log level, and
JSON-vs-plain formatting.

### Infrastructure

Path: `docker-compose.yml`

The local stack contains:

- `api` - runs `python -m app.api.server`.
- `worker` - runs `celery -A app.workers.celery_app:celery_app worker`.
- `postgres` - PostgreSQL 16 with a healthcheck.
- `redis` - Redis 7 with append-only persistence and a healthcheck.
- `minio` - object storage.
- `minio-init` - creates the configured bucket.

Volumes persist PostgreSQL, Redis, and MinIO data across restarts.

Application logs are intentionally stored by the container runtime for the MVP.
The repository does not write application log files. A later staging or
production deployment can ship the same JSON lines from container logs to Loki,
OpenSearch, or another centralized log backend without changing application
logging calls.

## Planned Product Boundaries

The README describes a platform for tabular AutoML with billing. The expected
future boundaries are:

- dataset ingestion and validation;
- training job creation and queueing;
- classical ML baseline training;
- model metric comparison and selection;
- artifact storage in MinIO;
- metadata and billing state in PostgreSQL;
- job coordination through Redis;
- prediction serving through API endpoints.

These boundaries should be introduced incrementally with explicit contracts and
tests. Avoid coupling the OpenAI Harness directly to persistence or billing
until those contracts exist.

## Data Flow Target

The intended end-to-end flow is:

1. User uploads a dataset and selects a target column.
2. API validates the request and records a training job.
3. Worker consumes the job and trains baseline models. Currently only a fake
   training task is implemented.
4. Worker stores model artifacts in MinIO and metadata in PostgreSQL.
5. Billing logic accounts for consumed credits.
6. API exposes model status, metrics, and prediction endpoints.
7. OpenAI Harness can evaluate prompts, dataset handling, and workflow quality
   around these product flows once the contracts are implemented.
