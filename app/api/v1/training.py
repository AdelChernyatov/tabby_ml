import logging
from typing import Annotated

from celery.result import AsyncResult
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.training_job import TrainingJob
from app.models.user import User
from app.schemas.training import (
    FakeTrainingRequest,
    TaskEnqueueResponse,
    TaskStatusResponse,
    TrainingFeasibilityRequest,
    TrainingFeasibilityResponse,
    TrainingJobEnqueueResponse,
    TrainingJobResponse,
    TrainingRequest,
)
from app.services.billing import (
    InsufficientBalanceError,
    calculate_feasibility_probe_price,
)
from app.services.training import TrainingRequestError, TrainingService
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


@router.post("/feasibility", response_model=TrainingFeasibilityResponse)
def run_training_feasibility_probe(
    payload: TrainingFeasibilityRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TrainingFeasibilityResponse:
    try:
        report = TrainingService(db).run_feasibility_probe(
            user_id=current_user.id,
            dataset_id=payload.dataset_id,
            target_column=payload.target_column,
            task_type=payload.task_type,
            model_types=payload.model_types,
            random_state=payload.random_state,
        )
    except InsufficientBalanceError as exc:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=str(exc),
        ) from exc
    except TrainingRequestError as exc:
        detail = str(exc)
        status_code = (
            status.HTTP_404_NOT_FOUND
            if detail == "Dataset not found"
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=status_code, detail=detail) from exc

    return TrainingFeasibilityResponse(
        feasible=report.feasible,
        task_type=report.task_type,
        target_column=report.target_column,
        row_count=report.row_count,
        evaluation_rows=report.evaluation_rows,
        small_sample_size=report.small_sample_size,
        large_sample_size=report.large_sample_size,
        min_baseline_gain=report.min_baseline_gain,
        min_learning_gain=report.min_learning_gain,
        probe_price=calculate_feasibility_probe_price(),
        models=[
            {
                "task_type": model.task_type,
                "model_type": model.model_type,
                "metric_name": model.metric_name,
                "baseline_score": model.baseline_score,
                "small_sample_score": model.small_sample_score,
                "large_sample_score": model.large_sample_score,
                "improvement_over_baseline": model.improvement_over_baseline,
                "learning_gain": model.learning_gain,
                "passed": model.passed,
                "reason": model.reason,
            }
            for model in report.models
        ],
        reason=report.reason,
    )


@router.post("/regression/linreg", response_model=TrainingJobEnqueueResponse)
def enqueue_linear_regression(
    payload: TrainingRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TrainingJobEnqueueResponse:
    return _enqueue_training(
        payload,
        current_user,
        db,
        task_type="regression",
        model_type="linreg",
    )


@router.post("/regression/randomforest", response_model=TrainingJobEnqueueResponse)
def enqueue_regression_random_forest(
    payload: TrainingRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TrainingJobEnqueueResponse:
    return _enqueue_training(
        payload,
        current_user,
        db,
        task_type="regression",
        model_type="randomforest",
    )


@router.post("/regression/catboost", response_model=TrainingJobEnqueueResponse)
def enqueue_regression_catboost(
    payload: TrainingRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TrainingJobEnqueueResponse:
    return _enqueue_training(
        payload,
        current_user,
        db,
        task_type="regression",
        model_type="catboost",
    )


@router.post("/classification/logreg", response_model=TrainingJobEnqueueResponse)
def enqueue_logistic_regression(
    payload: TrainingRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TrainingJobEnqueueResponse:
    return _enqueue_training(
        payload,
        current_user,
        db,
        task_type="classification",
        model_type="logreg",
    )


@router.post("/classification/randomforest", response_model=TrainingJobEnqueueResponse)
def enqueue_classification_random_forest(
    payload: TrainingRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TrainingJobEnqueueResponse:
    return _enqueue_training(
        payload,
        current_user,
        db,
        task_type="classification",
        model_type="randomforest",
    )


@router.post("/classification/catboost", response_model=TrainingJobEnqueueResponse)
def enqueue_classification_catboost(
    payload: TrainingRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TrainingJobEnqueueResponse:
    return _enqueue_training(
        payload,
        current_user,
        db,
        task_type="classification",
        model_type="catboost",
    )


@router.get("/jobs/{job_id}", response_model=TrainingJobResponse)
def get_training_job(
    job_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TrainingJobResponse:
    try:
        job = TrainingService(db).get_owned_job(job_id, current_user.id)
    except TrainingRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return _job_response(job)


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


def _enqueue_training(
    payload: TrainingRequest,
    current_user: User,
    db: Session,
    *,
    task_type: str,
    model_type: str,
) -> TrainingJobEnqueueResponse:
    try:
        job = TrainingService(db).enqueue_training_job(
            user_id=current_user.id,
            dataset_id=payload.dataset_id,
            target_column=payload.target_column,
            test_size=payload.test_size,
            random_state=payload.random_state,
            task_type=task_type,
            model_type=model_type,
        )
    except InsufficientBalanceError as exc:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=str(exc),
        ) from exc
    except TrainingRequestError as exc:
        detail = str(exc)
        status_code = (
            status.HTTP_404_NOT_FOUND
            if detail == "Dataset not found"
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=status_code, detail=detail) from exc

    logger.info(
        "training task queued",
        extra={
            "task_id": job.task_id,
            "job_id": job.id,
            "dataset_id": job.dataset_id,
            "task_type": job.task_type,
            "model_type": job.model_type,
        },
    )
    return TrainingJobEnqueueResponse(
        job_id=job.id,
        task_id=job.task_id or "",
        status=job.status,
        task_type=job.task_type,
        model_type=job.model_type,
    )


def _job_response(job: TrainingJob) -> TrainingJobResponse:
    return TrainingJobResponse(
        job_id=job.id,
        dataset_id=job.dataset_id,
        task_id=job.task_id,
        task_type=job.task_type,
        model_type=job.model_type,
        target_column=job.target_column,
        test_size=job.test_size,
        random_state=job.random_state,
        status=job.status,
        metrics=job.metrics,
        error=job.error,
    )
