# Tabby ML

Tabby ML is an early-stage backend and local web UI for an AutoML-light
platform on tabular data. The project lets a user upload a CSV/XLSX dataset,
run a selected classical ML training job, inspect metrics, use the trained
model for inference, and track usage through a simple credit-based billing
ledger.

The repository is intended as an MVP foundation for a billing-aware machine
learning service rather than a full AutoML platform. Automated best-model
selection, a production model registry, external payment processing, and
OpenAI-powered orchestration are planned surfaces, not current runtime
features.

## Stack

- Python 3.12
- FastAPI API
- Streamlit frontend
- Celery worker with Redis
- PostgreSQL with SQLAlchemy and Alembic
- MinIO object storage
- pandas, scikit-learn, CatBoost, joblib
- Docker Compose for local infrastructure

## What It Does

- user registration and JWT-based login;
- dataset upload, profiling, preview, and persistence;
- async training jobs for selected regression or classification models;
- model artifact storage and completed-model inference;
- wallet balance, ledger entries, local topups, and promo redemption;
- local Docker Compose stack for API, frontend, worker, database, Redis, MinIO,
  and nginx.

## Quick Start

Create a local environment file:

```sh
cp .env.example .env
```

Run the full local stack:

```sh
docker compose up --build
```

Default local entrypoints:

- frontend: `http://localhost:8501`
- API through nginx: `http://localhost:8000`
- health check: `http://localhost:8000/health`
- MinIO console: `http://localhost:9001`

## Documentation

Detailed setup, architecture, and verification commands live in `docs/`:

- [Documentation Index](docs/README.md)
- [Architecture](docs/architecture.md)
- [Local Development](docs/local-development.md)