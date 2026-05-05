import logging

from celery.result import AsyncResult
from fastapi import APIRouter

from app.schemas.training import (
    FakeTrainingRequest,
    TaskEnqueueResponse,
    TaskStatusResponse,
)
from app.workers.celery_app import celery_app
from app.workers.tasks import fake_train, ping

router = APIRouter(prefix="/training", tags=["training"])
logger = logging.getLogger(__name__)


@router.post("/test-task", response_model=TaskEnqueueResponse)
def enqueue_test_task() -> TaskEnqueueResponse:
    task = ping.delay()
    logger.info(
        "celery task queued",
        extra={
            "task_id": task.id,
            "task_name": "worker.ping",
        },
    )
    return TaskEnqueueResponse(task_id=task.id)


@router.post("/fake", response_model=TaskEnqueueResponse)
def enqueue_fake_training(payload: FakeTrainingRequest) -> TaskEnqueueResponse:
    task = fake_train.delay(payload.dataset_id, payload.target_column)
    logger.info(
        "celery task queued",
        extra={
            "task_id": task.id,
            "task_name": "training.fake_train",
            "dataset_id": payload.dataset_id,
            "target_column": payload.target_column,
        },
    )
    return TaskEnqueueResponse(task_id=task.id)


@router.get("/tasks/{task_id}", response_model=TaskStatusResponse)
def get_task_status(task_id: str) -> TaskStatusResponse:
    result = AsyncResult(task_id, app=celery_app)
    if not result.ready():
        return TaskStatusResponse(task_id=task_id, status=result.status)

    if result.successful():
        return TaskStatusResponse(
            task_id=task_id,
            status=result.status,
            result=result.result,
        )

    return TaskStatusResponse(
        task_id=task_id,
        status=result.status,
        error=str(result.result),
    )
