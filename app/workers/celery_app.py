import logging

from celery import Celery
from celery.signals import (
    task_failure,
    task_postrun,
    task_prerun,
    worker_ready,
    worker_shutdown,
)

from app.core.config import settings
from app.core.logging import configure_logging

configure_logging(settings.app_role)
logger = logging.getLogger(__name__)

celery_app = Celery(
    "tabby_ml",
    broker=settings.resolved_celery_broker_url,
    backend=settings.resolved_celery_result_backend,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    accept_content=["json"],
    result_serializer="json",
    task_serializer="json",
    task_track_started=True,
    timezone="UTC",
    worker_hijack_root_logger=False,
)


@worker_ready.connect
def log_worker_ready(**_kwargs) -> None:
    logger.info("worker ready")


@worker_shutdown.connect
def log_worker_shutdown(**_kwargs) -> None:
    logger.info("worker shutdown")


@task_prerun.connect
def log_task_started(task_id: str, task, **_kwargs) -> None:
    logger.info(
        "celery task started",
        extra={
            "task_id": task_id,
            "task_name": getattr(task, "name", None),
        },
    )


@task_postrun.connect
def log_task_finished(task_id: str, task, state: str, **_kwargs) -> None:
    logger.info(
        "celery task finished",
        extra={
            "task_id": task_id,
            "task_name": getattr(task, "name", None),
            "task_state": state,
        },
    )


@task_failure.connect
def log_task_failed(task_id: str, exception: Exception, sender, **_kwargs) -> None:
    logger.error(
        "celery task failed",
        exc_info=(type(exception), exception, exception.__traceback__),
        extra={
            "task_id": task_id,
            "task_name": getattr(sender, "name", None),
        },
    )
