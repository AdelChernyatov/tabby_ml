import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import models  # noqa: F401
from app.api.v1 import (
    admin_promo_router,
    auth_router,
    datasets_router,
    inference_router,
    promo_router,
    training_router,
    wallet_router,
)
from app.api.middleware import add_request_logging_middleware
from app.core.config import settings
from app.core.logging import configure_logging
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.services.promo import PromoService

configure_logging("api")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    logger.info("api startup")
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        PromoService(db).sync_seed_promos(settings.promo_seed_codes)
    try:
        yield
    finally:
        logger.info("api shutdown")


app = FastAPI(title="Tabby ML API", lifespan=lifespan)
add_request_logging_middleware(app)
app.include_router(auth_router)
app.include_router(wallet_router)
app.include_router(promo_router)
app.include_router(admin_promo_router)
app.include_router(datasets_router)
app.include_router(training_router)
app.include_router(inference_router)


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
