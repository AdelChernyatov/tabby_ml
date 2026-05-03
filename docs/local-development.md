# Local Development

## Prerequisites

- Python 3.12 or newer.
- Docker and Docker Compose for the full local stack.
- A `.env` file based on `.env.example`.

Runtime dependencies are declared in `pyproject.toml`. The API uses FastAPI,
SQLAlchemy, psycopg, Uvicorn, and pydantic-settings.

## Environment

Create a local `.env` from the example file:

```sh
cp .env.example .env
```

Important settings:

- `API_HOST`, `API_PORT` - API bind host and port.
- `POSTGRES_*` - database service configuration.
- `DATABASE_URL` - optional complete SQLAlchemy database URL override.
- `REDIS_HOST`, `REDIS_PORT` - Redis service configuration.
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
- MinIO console on `http://localhost:9001` by default.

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

The worker is designed for the Docker Compose network because it waits for
`postgres`, `redis`, and `minio` hostnames by default.

## Documentation Checks

For documentation-only edits, at minimum inspect the changed Markdown and verify
the expected files exist:

```sh
find docs -maxdepth 2 -type f | sort
```
