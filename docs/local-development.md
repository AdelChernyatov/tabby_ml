# Local Development

## Prerequisites

- Python 3.12 or newer.
- Docker and Docker Compose for the full local stack.
- A `.env` file based on `.env.example`.

Runtime dependencies are declared in `pyproject.toml`. The API uses FastAPI,
SQLAlchemy, psycopg, Uvicorn, Celery, Redis, MinIO, pandas, scikit-learn,
CatBoost, and pydantic-settings.

## Environment

Create a local `.env` from the example file:

```sh
cp .env.example .env
```

Important settings:

- `APP_ENV` - environment label included in application logs.
- `APP_ROLE` - default service label for local direct runs; Docker Compose
  overrides it per service.
- `LOG_LEVEL` - application log level, for example `INFO` or `DEBUG`.
- `LOG_FORMAT` - application log format. Defaults to `json`; set `plain` only
  for local debugging.
- `API_HOST`, `API_PORT` - API bind host and port.
- `POSTGRES_*` - database service configuration.
- `DATABASE_URL` - optional complete SQLAlchemy database URL override.
- `REDIS_HOST`, `REDIS_PORT` - Redis service configuration.
- `CELERY_BROKER_URL` - optional complete Celery broker URL. Defaults to Redis
  database 0 from `REDIS_HOST` and `REDIS_PORT`.
- `CELERY_RESULT_BACKEND` - optional complete Celery result backend URL.
  Defaults to Redis database 1 from `REDIS_HOST` and `REDIS_PORT`.
- `MINIO_*` - object storage and bucket configuration.
- `AUTH_SECRET_KEY` - key used to sign local JWT access tokens.
- `AUTH_ACCESS_TOKEN_EXPIRE_MINUTES` - access token lifetime.
- `SIGNUP_BONUS_CREDITS` - integer credits added during registration.
- `BILLING_TEST_MODE` - enables local `/wallet/topup` calls when true.
- `PROMO_SEED_CODES` - comma-separated startup promo seed entries in
  `code:credits:active|inactive:expires_at` format. Leave `expires_at` empty
  for no expiry, or use an ISO 8601 datetime.
- `WORKER_POLL_INTERVAL` - worker heartbeat interval in seconds.

Do not commit real secrets. The checked-in `.env.example` values are local
development defaults only.

## Run The Stack

```sh
docker compose up --build
```

Expected services:

- API on `http://localhost:8000` by default.
- API health endpoint at `http://localhost:8000/health`.
- Celery worker consuming from Redis.
- MinIO console on `http://localhost:9001` by default.

## Logs

Application logs are written to `stdout` as JSON lines for the MVP. Docker
Compose stores them as container logs; the application does not write `.log`
files or manage log rotation.

Useful commands:

```sh
docker compose logs -f api
docker compose logs -f worker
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

Available model endpoints are:

- `/training/regression/linreg`
- `/training/regression/randomforest`
- `/training/regression/catboost`
- `/training/classification/logreg`
- `/training/classification/randomforest`
- `/training/classification/catboost`

Training jobs run in Celery. V1 requires numeric feature columns only. Regression
jobs return `mae`, `rmse`, and `r2`; classification jobs return `accuracy`,
`precision_macro`, `recall_macro`, and `f1_macro`. V1 does not charge credits,
store model artifacts, or expose prediction endpoints.

The worker is designed for the Docker Compose network because Celery connects
to `redis` by default. For non-Docker local runs, set `REDIS_HOST=127.0.0.1` or
provide explicit `CELERY_BROKER_URL` and `CELERY_RESULT_BACKEND` values.

## Documentation Checks

For documentation-only edits, at minimum inspect the changed Markdown and verify
the expected files exist:

```sh
find docs -maxdepth 2 -type f | sort
```
