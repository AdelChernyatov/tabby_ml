from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import models  # noqa: F401
from app.api.v1 import auth_router, wallet_router
from app.core.config import settings
from app.db.base import Base
from app.db.session import engine


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Tabby ML API", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(wallet_router)


@app.get("/")
def root() -> dict[str, str]:
    return {
        "message": "Tabby ML API is running.",
        "healthcheck": "/health",
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "api",
        "postgres_host": settings.postgres_host,
        "redis_host": settings.redis_host,
        "minio_host": settings.minio_host,
    }
