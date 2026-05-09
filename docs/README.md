# Tabby ML Documentation

Tabby ML is an early-stage backend for an AutoML-light SaaS/MVP product. The
repository currently provides local infrastructure, a FastAPI service, a
Streamlit frontend, a Celery worker, persisted dataset uploads, and first-pass
async training jobs for classical models on tabular data, including persisted
model artifacts and completed-model inference.

## Current Snapshot

Implemented today:

- Python entry point in `main.py`.
- FastAPI application in `app/main.py` with `/`, `/health`, and auth endpoints:
  `POST /auth/register`, `POST /auth/login`, and `GET /auth/me`.
- Streamlit frontend in `app/frontend/streamlit_app.py` for registration,
  login, dataset upload, single-model training, metrics, inference, model
  download, wallet, topups, and promo redemption.
- PostgreSQL-backed `User` model with a minimal repository and auth service.
- Password hashing and compact HS256 JWT helpers in `app/core/security.py`.
- Wallet and ledger-backed credit accounting with signup bonuses and local
  test-mode topups.
- Training credit charges with model, row-count, and column-count based pricing.
- A 1-credit training feasibility probe that compares small-sample model
  learning against a baseline before full training is charged.
- Promo code redemption with one redemption per user and `promo_bonus` ledger
  entries.
- Dataset upload endpoints for `.csv` and `.xlsx` files, including persisted
  MinIO-backed uploads and analyze-only previews.
- Celery worker configuration with Redis-backed task queue.
- Training task endpoints for queue smoke checks, fake training jobs, and
  persisted async jobs for Linear Regression, Logistic Regression, Random
  Forest, and CatBoost, plus a feasibility probe endpoint.
- Model artifacts stored as `.joblib` pipelines in MinIO with metadata in
  PostgreSQL.
- Paid inference endpoints for single-row prediction, batch JSON/CSV
  prediction, and one-time paid model export.
- Alembic migrations for database schema evolution.
- Settings object in `app/config.py`.
- Docker Compose stack with frontend, API, worker, PostgreSQL, Redis, MinIO,
  and MinIO bucket initialization.

Not implemented yet:

- model registry;
- automated best-model selection;
- OpenAI SDK, Agents SDK, or Evals API integration.

## Document Map

- [Architecture](architecture.md) describes the current runtime shape and
  planned component boundaries.
- [Local Development](local-development.md) explains environment variables,
  Docker Compose startup, and quick verification commands.
- [OpenAI Harness](openai-harness.md) defines the intended coordination and
  evaluation layer for future OpenAI-powered workflows.

## Documentation Rules

Keep documentation evidence-based. If a feature is not represented in code,
label it as planned. When adding implementation, update the corresponding
document and include an executable verification command in the change summary.
