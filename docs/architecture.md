# Architecture

This document reflects the repository as it exists now. Planned platform
behavior is called out separately from implemented behavior.

## Runtime Components

### API Service

Paths:

- `app/main.py` - FastAPI application and route registration.
- `app/api/server.py` - Uvicorn launcher used by Docker Compose.
- `app/api/v1/auth.py` - auth routes.

The API service uses FastAPI. It currently exposes:

- `GET /` - returns a JSON message that the API is running.
- `GET /health` - returns a JSON health payload with configured dependency
  hostnames.
- `POST /auth/register` - creates a user with a hashed password.
- `POST /auth/login` - verifies credentials and returns a Bearer access token.
- `GET /auth/me` - returns the current user from the Bearer token.

The auth code is split into small backend layers:

- `app/models/user.py` - SQLAlchemy `User` model.
- `app/schemas/auth.py` - request and response schemas.
- `app/repositories/users.py` - user persistence helpers.
- `app/services/auth.py` - registration and login business logic.
- `app/api/deps.py` - `get_current_user` dependency.
- `app/core/security.py` - password hashing and HS256 JWT helpers.

The API creates the current SQLAlchemy metadata on startup for local MVP
development. Alembic migrations are still planned. The API does not yet connect
to Redis, MinIO, training code, billing logic, or OpenAI APIs.

### Worker Service

Path: `app/worker.py`

The worker waits until PostgreSQL, Redis, and MinIO TCP ports are reachable. It
then enters a heartbeat loop controlled by `WORKER_POLL_INTERVAL`.

The queue consumer, training orchestration, billing updates, artifact handling,
and OpenAI Harness integration are not implemented yet.

### Settings

Path: `app/config.py`

Settings are defined with `pydantic_settings.BaseSettings` and read from `.env`.
The settings file covers API, PostgreSQL, Redis, MinIO, and worker polling
configuration, plus auth token settings. The SQLAlchemy database URL is derived
from the PostgreSQL settings unless `DATABASE_URL` is provided directly.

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
