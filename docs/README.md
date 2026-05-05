# Tabby ML Documentation

Tabby ML is an early-stage backend for an AutoML-light SaaS/MVP product. The
repository currently provides local infrastructure, a minimal FastAPI service,
and a placeholder worker for a future platform that will train classical models
on tabular data, select the best model by metrics, store artifacts, and serve
predictions through an API or web UI.

## Current Snapshot

Implemented today:

- Python entry point in `main.py`.
- FastAPI application in `app/main.py` with `/`, `/health`, and auth endpoints:
  `POST /auth/register`, `POST /auth/login`, and `GET /auth/me`.
- PostgreSQL-backed `User` model with a minimal repository and auth service.
- Password hashing and compact HS256 JWT helpers in `app/core/security.py`.
- Wallet and ledger-backed credit accounting with signup bonuses and local
  test-mode topups.
- Promo code redemption with one redemption per user and `promo_bonus` ledger
  entries.
- Analyze-only dataset upload endpoint for `.csv` and `.xlsx` files that
  returns schema, target options, and preview rows without persisting the file.
- Celery worker configuration with Redis-backed task queue.
- Training task endpoints for queue smoke checks and fake training jobs.
- Settings object in `app/config.py`.
- Docker Compose stack with API, worker, PostgreSQL, Redis, MinIO, and MinIO
  bucket initialization.

Not implemented yet:

- model training or model registry;
- prediction endpoints;
- persisted dataset storage and training pipeline handoff;
- real model training or persisted training job tracking;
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
