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
development. Alembic migrations are still planned. The API does not yet connect
to Redis, MinIO, training code, paid billing providers, or OpenAI APIs.

### Worker Service

Path: `app/worker.py`

The worker waits until PostgreSQL, Redis, and MinIO TCP ports are reachable. It
then enters a heartbeat loop controlled by `WORKER_POLL_INTERVAL`.

The queue consumer, training orchestration, paid billing provider integration,
artifact handling, and OpenAI Harness integration are not implemented yet.

### Settings

Path: `app/config.py`

Settings are defined with `pydantic_settings.BaseSettings` and read from `.env`.
The settings file covers API, PostgreSQL, Redis, MinIO, and worker polling
configuration, plus auth token settings. The SQLAlchemy database URL is derived
from the PostgreSQL settings unless `DATABASE_URL` is provided directly.
Billing settings cover the signup bonus amount, whether local test topups are
enabled, and startup promo code seeding through `PROMO_SEED_CODES`.

### Infrastructure

Path: `docker-compose.yml`

The local stack contains:

- `api` - runs `python -m app.api.server`.
- `worker` - runs `python -m app.worker`.
- `postgres` - PostgreSQL 16 with a healthcheck.
- `redis` - Redis 7 with append-only persistence and a healthcheck.
- `minio` - object storage.
- `minio-init` - creates the configured bucket.

Volumes persist PostgreSQL, Redis, and MinIO data across restarts.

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
3. Worker consumes the job and trains baseline models.
4. Worker stores model artifacts in MinIO and metadata in PostgreSQL.
5. Billing logic accounts for consumed credits.
6. API exposes model status, metrics, and prediction endpoints.
7. OpenAI Harness can evaluate prompts, dataset handling, and workflow quality
   around these product flows once the contracts are implemented.
