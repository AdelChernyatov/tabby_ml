# Architecture

This document reflects the repository as it exists now. Planned platform
behavior is called out separately from implemented behavior.

## Runtime Components

### Frontend Service

Paths:

- `app/frontend/streamlit_app.py` - Streamlit application.
- `app/frontend/api_client.py` - small HTTP client for the FastAPI backend.

The Docker Compose `frontend` service runs Streamlit on port `8501` and uses
`TABBY_API_BASE_URL=http://nginx` inside the Compose network, so frontend API
requests go through the same nginx entrypoint as external API clients. For
local direct runs, the frontend defaults to `http://127.0.0.1:8000` unless
`TABBY_API_BASE_URL` is set.

The frontend is a thin API client and does not own product state. It currently
supports:

- registration and login through `/auth/register` and `/auth/login`;
- in-memory session token storage through Streamlit session state;
- current user lookup through `/auth/me`;
- authenticated `.csv` and `.xlsx` dataset upload through `/datasets`;
- dataset schema, target options, and preview display;
- one selected training job at a time through the implemented model-specific
  `/training/...` endpoints, with the selected model's credit cost displayed
  before enqueue;
- an explicit training feasibility probe for the selected dataset, target,
  task, and model before launching full training;
- persisted training job polling through `/training/jobs/{job_id}`;
- metric and error display from the training job response;
- an `Инференс` tab for completed jobs with single-row prediction, batch
  prediction, CSV result download, and paid `.joblib` model download;
- wallet, ledger, promo redemption, and local test topup flows.

The frontend does not implement dataset history, job history, model comparison,
admin promo management, or persistent browser token storage.

### API Service

Paths:

- `app/main.py` - FastAPI application and route registration.
- `app/api/server.py` - Uvicorn launcher used by Docker Compose.
- `app/api/v1/auth.py` - auth routes.
- `app/api/v1/wallet.py` - wallet and ledger routes.
- `app/api/v1/promo.py` - promo redemption and local admin promo routes.
- `app/api/v1/datasets.py` - analyze-only dataset upload route.
- `app/api/v1/inference.py` - completed-model inference and export routes.
- `app/api/v1/training.py` - Celery-backed training job endpoints.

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
- `POST /datasets` - accepts an authenticated multipart `.csv` or `.xlsx`
  upload, parses and profiles it, stores the original file in MinIO, stores
  dataset metadata in PostgreSQL, and returns `dataset_id`, filename, file
  type, row count, column count, column profiles, target options, and up to 20
  preview rows.
- `POST /datasets/analyze` - accepts an authenticated multipart `.csv` or
  `.xlsx` upload, parses it during the request, and returns filename, file
  type, row count, column count, column profiles, target options, and up to 20
  preview rows. The endpoint does not persist the file, selected target, or
  dataset metadata.
- `POST /training/test-task` - enqueues a minimal Celery ping task.
- `POST /training/fake` - enqueues a fake training task with `dataset_id` and
  `target_column`.
- `POST /training/feasibility` - charges 1 credit and runs a synchronous
  feasibility probe for an authenticated persisted dataset, selected target,
  task type, and one or more supported model types. The probe validates the
  data, keeps a holdout set, trains each selected model on small and large
  samples, compares the larger run against a Dummy baseline, and returns
  per-model pass/fail metrics. The base sample sizes are 20 and 50 rows. For
  multiclass classification, sample sizes grow with class count so each class
  has representation in the probe.
- `POST /training/regression/linreg` - creates an authenticated async training
  job for scikit-learn Linear Regression.
- `POST /training/regression/randomforest` - creates an authenticated async
  training job for scikit-learn Random Forest regression.
- `POST /training/regression/catboost` - creates an authenticated async
  training job for CatBoost regression.
- `POST /training/classification/logreg` - creates an authenticated async
  training job for scikit-learn Logistic Regression.
- `POST /training/classification/randomforest` - creates an authenticated async
  training job for scikit-learn Random Forest classification.
- `POST /training/classification/catboost` - creates an authenticated async
  training job for CatBoost classification.
- `GET /training/jobs/{job_id}` - returns the authenticated user's persisted
  training job status, selected task/model type, metrics, and error details.
- `GET /training/tasks/{task_id}` - returns Celery task status and, when
  complete, the task result or error.
- `POST /inference/jobs/{job_id}/predict` - charges 1 credit and returns a
  single prediction for a completed job.
- `POST /inference/jobs/{job_id}/batch` - charges
  `10 + ceil(rows / 100) * 5` credits and returns JSON batch predictions for
  up to 5000 uploaded CSV/XLSX rows.
- `POST /inference/jobs/{job_id}/batch.csv` - runs the same paid batch
  prediction contract and returns CSV.
- `GET /inference/jobs/{job_id}/model` - charges a one-time 50-credit export
  fee per job and returns the stored `.joblib` pipeline artifact.

Model-specific training endpoints run the same feasibility probe for the
selected model before queueing the Celery task. If the probe does not find
enough signal, the API charges only the 1-credit feasibility probe and rejects
the full training request. If the probe passes, the API records an idempotent
`feasibility_probe_charge`, charges the model-specific `training_charge`, and
then queues the Celery task. If worker execution later marks the job as failed,
the original `training_charge` amount is credited back through an idempotent
`training_refund` ledger entry. The feasibility probe charge remains charged
because the probe already ran before queueing.

Classification feasibility also diagnoses target selection mistakes before
training. Numeric high-cardinality targets are rejected with a recommendation to
use regression, almost-unique labels are rejected as unsuitable classification
targets, and many-class datasets are accepted only when they have enough rows
and at least six examples per class for a reliable small probe.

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
- `app/services/billing.py` - `credit`, `charge`, `check_balance`, and training
  price calculation logic.

Feasibility probe charges are recorded as `feasibility_probe_charge` debit
ledger entries related to `training_feasibility_probe` and are idempotent for
the dataset, target column, and task type. Training billing charges are recorded
as `training_charge` debit ledger entries related to the created
`training_job`. Linear Regression and Logistic Regression cost 10 credits for a
100-row, 10-column dataset, Random Forest costs 30, and CatBoost costs 60. The
API scales that base price with
`ceil(base_price * row_count / 100 * column_count / 10)` and enforces a minimum
1-credit charge. Inference billing uses `inference_charge` debit ledger entries
keyed by a hash of job id, request kind, and caller-supplied idempotency key.
Model export billing uses a one-time `model_export_charge` debit ledger entry
related to the `training_job`.

Model artifacts are stored through a dedicated boundary:

- `app/models/model_artifact.py` - artifact metadata including MinIO key, type,
  status, size, checksum, and owning training job.
- `app/repositories/model_artifacts.py` - artifact persistence helpers.
- `app/services/model_artifacts.py` - MinIO object key, upload, and retrieval
  orchestration.

The v1 artifact type is `pipeline_joblib`, a serialized scikit-learn `Pipeline`
containing preprocessing and the trained estimator.

Promo codes are stored and redeemed through the billing boundary:

- `app/models/promo.py` - promo code definitions and per-user redemption
  records.
- `app/repositories/promos.py` - promo lookup, seed upsert, and redemption
  persistence helpers.
- `app/services/promo.py` - active/expiry/redeemed checks and
  `BillingService.credit(..., "promo_bonus", ...)` orchestration.

Alembic migrations now define the PostgreSQL schema. The API still calls
`Base.metadata.create_all` during startup as a local MVP fallback, but schema
changes should be added through Alembic revisions. The API connects to Redis
through Celery to enqueue background tasks and to MinIO for persisted dataset
uploads and model artifacts. Paid billing provider integration and OpenAI APIs
are not implemented.

The API configures application logging at startup and writes JSON lines to
standard output. A FastAPI middleware assigns or propagates `X-Request-ID`, adds
the request id to response headers, and records one structured HTTP event per
request with method, path, status, duration, and client host. Uvicorn access
logs are disabled in the Compose launcher to avoid duplicate non-application
request logs.

Docker Compose does not publish API container ports directly. nginx is the
external HTTP entrypoint and forwards traffic to one or more API containers on
the internal Compose network. API containers can be scaled manually with
`docker compose up --scale api=N`.

### Nginx Service

Path: `deploy/nginx/default.conf`

The Docker Compose `nginx` service publishes the external API port and proxies
all HTTP requests to `api:8000`. It uses Docker DNS (`127.0.0.11`) so the
service name can resolve API replicas inside the Compose network. The proxy
forwards the original `Host`, `X-Real-IP`, and `X-Forwarded-*` headers and
allows uploads larger than the current 10 MB dataset limit.

### Worker Service

Paths:

- `app/workers/celery_app.py` - Celery application configuration.
- `app/workers/tasks.py` - registered Celery tasks.
- `app/worker.py` - legacy placeholder loop, no longer used by Docker Compose.

The Docker Compose `worker` service runs a Celery worker with Redis as the
broker and result backend. Worker containers can be scaled manually with
`docker compose up --scale worker=N`; each container defaults to
`CELERY_WORKER_CONCURRENCY=1` for local ML workloads. Implemented tasks are:

- `worker.ping` - returns a minimal `{"status": "ok"}` payload for queue
  verification.
- `training.fake_train` - sleeps briefly and returns fake model metrics for a
  supplied dataset id and target column.
- `training.train_model` - loads a persisted dataset from MinIO, validates
  training data, builds a preprocessing-plus-estimator pipeline, trains the
  selected scikit-learn or CatBoost model, writes a `.joblib` model artifact to
  MinIO, writes artifact metadata and compact metrics to PostgreSQL, and marks
  the training job completed or failed.

Paid billing provider integration and OpenAI Harness integration are not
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
`CELERY_BROKER_URL` or `CELERY_RESULT_BACKEND` is provided directly. nginx uses
`API_PUBLIC_PORT` from the Compose environment for the external API port, while
API containers bind to port `8000` inside the Compose network.
Billing settings cover the signup bonus amount, whether local test topups are
enabled, and startup promo code seeding through `PROMO_SEED_CODES`.
Logging settings cover the environment label, service role, log level, and
JSON-vs-plain formatting.

### Infrastructure

Path: `docker-compose.yml`

The local stack contains:

- `frontend` - runs Streamlit for the local MVP web UI.
- `nginx` - publishes the external API port and load balances API traffic.
- `migrate` - one-shot Alembic migration runner used before API startup.
- `api` - runs `python -m app.api.server`.
- `worker` - runs `celery -A app.workers.celery_app:celery_app worker`.
- `postgres` - PostgreSQL 16 with a healthcheck.
- `redis` - Redis 7 with append-only persistence and a healthcheck.
- `minio` - object storage.
- `minio-init` - creates the configured bucket.

Volumes persist PostgreSQL, Redis, and MinIO data across restarts.

The API and worker services are designed for manual Docker Compose scaling:

```sh
docker compose up --build --scale api=3 --scale worker=2
```

The API service does not publish host ports, so multiple API containers can run
without port conflicts. nginx keeps the external API URL stable at
`http://localhost:${API_PUBLIC_PORT:-8000}`. Workers share Redis as the Celery
broker and result backend.

Application logs are intentionally stored by the container runtime for the MVP.
The repository does not write application log files. A later staging or
production deployment can ship the same JSON lines from container logs to Loki,
OpenSearch, or another centralized log backend without changing application
logging calls.

## Planned Product Boundaries

The README describes a platform for tabular AutoML with billing. The expected
future boundaries are:

- extended dataset ingestion and validation;
- richer training job creation and queueing;
- broader classical ML baseline training;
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

1. User uploads a dataset; the API stores the file in MinIO and metadata in
   PostgreSQL.
2. User selects a target column and one of the supported training endpoints.
3. API validates ownership and runs a small feasibility probe against a
   baseline.
4. If the probe passes, API charges the user's wallet and records a queued
   training job. If it fails, full training is rejected without a full training
   charge.
5. Worker consumes the job, loads the dataset from MinIO, trains the selected
   model, stores the `.joblib` pipeline in MinIO, and writes artifact
   metadata, metrics, and status to PostgreSQL.
6. API inference endpoints load completed model artifacts for paid predictions
   and paid model export.
7. OpenAI Harness can evaluate prompts, dataset handling, and workflow quality
   around these product flows once the contracts are implemented.
