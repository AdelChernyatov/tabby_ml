# Local Development

## Prerequisites

- Python 3.12 or newer.
- Docker and Docker Compose for the full local stack.
- A `.env` file based on `.env.example`.

Runtime dependencies are declared in `pyproject.toml`. The API uses FastAPI,
SQLAlchemy, psycopg, Uvicorn, Celery, Redis, MinIO, pandas, scikit-learn,
CatBoost, joblib, Alembic, and pydantic-settings. The local web UI uses
Streamlit and requests.

## Environment

Create a local `.env` from the example file:

```sh
cp .env.example .env
```

## Secrets

The checked-in `.env.example` values are local development defaults. Do not
commit real secrets in `.env`.

For a private local JWT signing key, generate a random value:

```sh
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Put the generated value in `.env`:

```env
AUTH_SECRET_KEY=<generated-value>
```

For local-only Docker Compose runs, the example PostgreSQL and MinIO passwords
can be left as-is. If the stack is shared, exposed outside the machine, or used
with non-local data, replace these values in `.env` as well:

```env
POSTGRES_PASSWORD=<generated-value>
MINIO_ROOT_PASSWORD=<generated-value>
```

Important settings:

- `APP_ENV` - environment label included in application logs.
- `APP_ROLE` - default service label for local direct runs; Docker Compose
  overrides it per service.
- `TABBY_API_BASE_URL` - API base URL used by the Streamlit frontend. Docker
  Compose sets this to `http://nginx` for the `frontend` service so local UI
  requests use the same API load balancer as external clients.
- `LOG_LEVEL` - application log level, for example `INFO` or `DEBUG`.
- `LOG_FORMAT` - application log format. Defaults to `json`; set `plain` only
  for local debugging.
- `API_HOST`, `API_PORT` - API bind host and port.
- `API_PUBLIC_PORT` - host port exposed by nginx for the API. Defaults to
  `8000`.
- `POSTGRES_*` - database service configuration.
- `DATABASE_URL` - optional complete SQLAlchemy database URL override.
- `REDIS_HOST`, `REDIS_PORT` - Redis service configuration.
- `CELERY_BROKER_URL` - optional complete Celery broker URL. Defaults to Redis
  database 0 from `REDIS_HOST` and `REDIS_PORT`.
- `CELERY_RESULT_BACKEND` - optional complete Celery result backend URL.
  Defaults to Redis database 1 from `REDIS_HOST` and `REDIS_PORT`.
- `CELERY_WORKER_CONCURRENCY` - number of tasks each worker container runs at
  once. Defaults to `1`; scale worker containers for more parallel jobs.
- `MINIO_*` - object storage and bucket configuration.
- `AUTH_SECRET_KEY` - key used to sign local JWT access tokens.
- `AUTH_ACCESS_TOKEN_EXPIRE_MINUTES` - access token lifetime.
- `SIGNUP_BONUS_CREDITS` - integer credits added during registration.
- `BILLING_TEST_MODE` - enables local `/wallet/topup` calls when true.
- `PROMO_SEED_CODES` - comma-separated startup promo seed entries in
  `code:credits:active|inactive:expires_at` format. Leave `expires_at` empty
  for no expiry, or use an ISO 8601 datetime.
- `WORKER_POLL_INTERVAL` - worker heartbeat interval in seconds.

## Run The Stack

```sh
docker compose up --build
```

Expected services:

- Streamlit frontend on `http://localhost:8501` by default.
- API on `http://localhost:8000` by default through nginx.
- API health endpoint at `http://localhost:8000/health`.
- nginx reverse proxy forwarding API traffic to one or more API containers.
- one-shot database migration service that exits after Alembic upgrades finish.
- Celery worker consuming from Redis.
- MinIO console on `http://localhost:9001` by default.

The frontend supports registration, login, authenticated dataset upload,
single-model training job submission, job status polling, metrics display,
single-row and batch inference for completed jobs, paid `.joblib` model
download, wallet balance, ledger display, promo redemption, and local test
topups. It stores the access token only in the current Streamlit session state.

## Database Migrations

Alembic revisions define the database schema:

```sh
uv run alembic upgrade head
```

For local databases that were created before Alembic but already match the
baseline schema, stamp the baseline and then upgrade:

```sh
uv run alembic stamp 20260509_0001
uv run alembic upgrade head
```

The API still runs `Base.metadata.create_all` on startup as a local fallback,
but new schema changes should be represented as Alembic revisions. Docker
Compose runs migrations through a separate one-shot `migrate` service before
API containers start. That bootstrap command upgrades a fresh database and, for
old local databases created before Alembic, stamps the matching baseline before
applying newer revisions.

Run migrations explicitly when needed:

```sh
docker compose run --rm migrate
```

Scale API and worker containers manually with Docker Compose:

```sh
docker compose up --build --scale api=3 --scale worker=2
```

The API containers do not publish host ports directly. nginx publishes the
external API port and resolves the `api` service through Docker DNS, so multiple
API containers can share the same external `http://localhost:8000` entrypoint.
Workers share Redis as the Celery broker and result backend. Keep
`CELERY_WORKER_CONCURRENCY=1` for local ML workloads unless the machine has
enough CPU and memory for multiple training jobs per worker container.

## Logs

Application logs are written to `stdout` as JSON lines for the MVP. Docker
Compose stores them as container logs; the application does not write `.log`
files or manage log rotation.

Useful commands:

```sh
docker compose logs -f api
docker compose logs -f nginx
docker compose logs -f worker
docker compose logs -f frontend
```

Each application log event includes a timestamp, level, service, environment,
logger name, message, and contextual fields such as `request_id`, HTTP status,
duration, user id, task id, or ledger entry id when available. Request bodies,
passwords, bearer tokens, and service credentials must not be logged.

## Quick Local Checks

Run the main entry point:

```sh
python main.py
```

Run the API without Docker:

```sh
API_HOST=127.0.0.1 API_PORT=8000 python -m app.api.server
```

Then check:

```sh
curl http://127.0.0.1:8000/health
```

Run the Streamlit frontend without Docker:

```sh
TABBY_API_BASE_URL=http://127.0.0.1:8000 uv run streamlit run app/frontend/streamlit_app.py
```

When the full Docker Compose stack is running, open:

```text
http://localhost:8501
```

Minimal Streamlit flow:

1. Register or log in from the first screen.
2. Upload a `.csv` or `.xlsx` dataset from the Dataset tab.
3. Confirm the saved dataset summary, schema, target options, and preview.
4. Select a target column, task type, and one model from the Training tab.
5. Optionally run the 1-credit feasibility probe.
6. Start the job and wait for the status panel to show metrics or an error.
7. Use the Inference tab to run a single prediction, upload a batch file, or
   prepare a `.joblib` model download.
8. Use the Balance tab to inspect credits, redeem a promo code, or run a local
   test topup while `BILLING_TEST_MODE=true`.

Minimal auth and wallet flow:

```sh
curl -X POST http://127.0.0.1:8000/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"user@example.com","password":"password123"}'

curl http://127.0.0.1:8000/auth/me \
  -H 'Authorization: Bearer <access_token>'

curl http://127.0.0.1:8000/wallet \
  -H 'Authorization: Bearer <access_token>'

curl -X POST http://127.0.0.1:8000/wallet/topup \
  -H 'Authorization: Bearer <access_token>' \
  -H 'Content-Type: application/json' \
  -d '{"amount":500,"idempotency_key":"local-topup-1"}'

curl -X POST http://127.0.0.1:8000/promo/redeem \
  -H 'Authorization: Bearer <access_token>' \
  -H 'Content-Type: application/json' \
  -d '{"code":"WELCOME500"}'

curl http://127.0.0.1:8000/wallet/ledger \
  -H 'Authorization: Bearer <access_token>'
```

Registration returns the access token directly and creates the user's wallet
with the configured signup bonus. Promo redemption adds a `promo_bonus` ledger
entry and cannot be repeated by the same user.

Persist a local dataset upload for training:

```sh
curl -X POST http://127.0.0.1:8000/datasets \
  -H 'Authorization: Bearer <access_token>' \
  -F 'file=@/path/to/dataset.csv'
```

The response includes `dataset_id`, schema/profile information, target options,
and preview rows. The original dataset file is stored in MinIO and metadata is
stored in PostgreSQL.

Analyze a local dataset upload without persisting the file:

```sh
curl -X POST http://127.0.0.1:8000/datasets/analyze \
  -H 'Authorization: Bearer <access_token>' \
  -F 'file=@/path/to/dataset.csv'
```

The endpoint supports `.csv` with pandas defaults and `.xlsx` using the first
worksheet. Both dataset endpoints return schema, target options, and 20 preview
rows. Current local uploads are limited to 10 MB.

Minimal Celery queue check while the Docker Compose stack is running:

```sh
curl -X POST http://127.0.0.1:8000/training/test-task

curl http://127.0.0.1:8000/training/tasks/<task_id>
```

Fake training task:

```sh
curl -X POST http://127.0.0.1:8000/training/fake \
  -H 'Content-Type: application/json' \
  -d '{"dataset_id":"dataset-1","target_column":"price"}'

curl http://127.0.0.1:8000/training/tasks/<task_id>
```

Persisted async model training:

```sh
curl -X POST http://127.0.0.1:8000/training/regression/linreg \
  -H 'Authorization: Bearer <access_token>' \
  -H 'Content-Type: application/json' \
  -d '{"dataset_id":1,"target_column":"price"}'

curl http://127.0.0.1:8000/training/jobs/<job_id> \
  -H 'Authorization: Bearer <access_token>'
```

Training feasibility probe:

```sh
curl -X POST http://127.0.0.1:8000/training/feasibility \
  -H 'Authorization: Bearer <access_token>' \
  -H 'Content-Type: application/json' \
  -d '{"dataset_id":1,"target_column":"price","task_type":"regression","model_types":["linreg"]}'
```

Available model endpoints are:

- `/training/regression/linreg`
- `/training/regression/randomforest`
- `/training/regression/catboost`
- `/training/classification/logreg`
- `/training/classification/randomforest`
- `/training/classification/catboost`

Before a model-specific training endpoint creates a full job, it runs the same
feasibility probe for the selected model. The probe requires at least 63 rows,
keeps a holdout set, and compares a larger training sample against a Dummy
baseline. Base sample sizes are 20 and 50 rows. For multiclass classification,
the probe adapts those sizes to `max(20, class_count * 2)` and
`max(50, class_count * 5)`. Classification probes use `f1_macro`; regression
probes use relative RMSE reduction. A model passes when it improves over the
baseline by at least 5% and either improves by at least 2% between the small and
large sample or already shows enough signal on the smaller sample.

Classification probes reject likely target-selection mistakes before training:
numeric high-cardinality targets should use regression, almost-unique labels are
not suitable class labels, and each class must have at least six examples. If a
many-class dataset cannot provide the adaptive training and holdout rows, the
API returns a concrete row requirement instead of rejecting solely because there
are more than 20 classes.

Training jobs run in Celery. Numeric feature columns pass through unchanged, and
non-numeric feature columns are TF-IDF encoded inside a serialized pipeline
before model training. Regression jobs return `mae`, `rmse`, and `r2`;
classification jobs return `accuracy`, `precision_macro`, `recall_macro`, and
`f1_macro`. Completed jobs store a `pipeline_joblib` artifact in MinIO and a
`model_artifacts` metadata row in PostgreSQL.

The feasibility probe costs 1 credit and is idempotent for the dataset, target,
and task type. Training enqueue charges full training credits only after the
probe passes and before the Celery task is queued. Linear models cost 10
credits, Random Forest costs 30 credits, and CatBoost costs 60 credits for a
100-row, 10-column dataset. The formula is
`ceil(base_price * row_count / 100 * column_count / 10)` with a minimum charge
of 1 credit. Classification and regression variants use the same model-family
prices. If the probe fails, the API returns `400 Bad Request`, charges only the
probe, and no training job is created. If the wallet balance is too low, the API
returns `402 Payment Required` and no training job is created. If a queued
training job later fails in the worker, the `training_charge` amount is credited
back with a `training_refund` ledger entry for that job. The completed
feasibility probe charge is not refunded.

Completed-model inference:

```sh
curl -X POST http://127.0.0.1:8000/inference/jobs/<job_id>/predict \
  -H 'Authorization: Bearer <access_token>' \
  -H 'Content-Type: application/json' \
  -d '{"idempotency_key":"predict-1","features":{"feature_a":42,"feature_b":420}}'

curl -X POST http://127.0.0.1:8000/inference/jobs/<job_id>/batch \
  -H 'Authorization: Bearer <access_token>' \
  -F 'idempotency_key=batch-1' \
  -F 'file=@/path/to/features.csv'

curl -X POST http://127.0.0.1:8000/inference/jobs/<job_id>/batch.csv \
  -H 'Authorization: Bearer <access_token>' \
  -F 'idempotency_key=batch-csv-1' \
  -F 'file=@/path/to/features.csv' \
  -o predictions.csv

curl http://127.0.0.1:8000/inference/jobs/<job_id>/model \
  -H 'Authorization: Bearer <access_token>' \
  -o model.joblib
```

Single prediction costs 1 credit. Batch prediction accepts CSV/XLSX files up to
10 MB and 5000 rows, and costs `10 + ceil(rows / 100) * 5` credits. Model
export costs 50 credits once per completed job; repeated downloads of the same
job use the idempotent ledger entry and do not charge again. Batch files must
contain the feature columns used during training. A target column may be
included and is ignored.

The worker is designed for the Docker Compose network because Celery connects
to `redis` by default. For non-Docker local runs, set `REDIS_HOST=127.0.0.1` or
provide explicit `CELERY_BROKER_URL` and `CELERY_RESULT_BACKEND` values.

## Documentation Checks

For documentation-only edits, at minimum inspect the changed Markdown and verify
the expected files exist:

```sh
find docs -maxdepth 2 -type f | sort
```
