from typing import Annotated

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.inference import (
    BatchPredictionResponse,
    PredictionResult,
    SinglePredictionRequest,
    SinglePredictionResponse,
)
from app.services.billing import InsufficientBalanceError
from app.services.inference import InferenceError, InferenceService

router = APIRouter(prefix="/inference", tags=["inference"])


@router.post("/jobs/{job_id}/predict", response_model=SinglePredictionResponse)
def predict_single(
    job_id: int,
    payload: SinglePredictionRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> SinglePredictionResponse:
    try:
        prediction = InferenceService(db).predict_single(
            user_id=current_user.id,
            job_id=job_id,
            features=payload.features,
            idempotency_key=payload.idempotency_key,
        )
    except InsufficientBalanceError as exc:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=str(exc),
        ) from exc
    except InferenceError as exc:
        raise _inference_http_exception(exc) from exc

    return SinglePredictionResponse(
        job_id=prediction.job.id,
        task_type=prediction.job.task_type,
        model_type=prediction.job.model_type,
        target_column=prediction.job.target_column,
        price=prediction.price,
        result=PredictionResult(
            prediction=prediction.result.prediction,
            probabilities=prediction.result.probabilities,
        ),
    )


@router.post("/jobs/{job_id}/batch", response_model=BatchPredictionResponse)
async def predict_batch_json(
    job_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str, Form(min_length=1, max_length=128)],
    file: Annotated[UploadFile, File()],
) -> BatchPredictionResponse:
    prediction = await _predict_batch(
        job_id=job_id,
        current_user=current_user,
        db=db,
        idempotency_key=idempotency_key,
        file=file,
    )
    return BatchPredictionResponse(
        job_id=prediction.job.id,
        task_type=prediction.job.task_type,
        model_type=prediction.job.model_type,
        target_column=prediction.job.target_column,
        row_count=prediction.row_count,
        price=prediction.price,
        predictions=prediction.rows,
    )


@router.post("/jobs/{job_id}/batch.csv")
async def predict_batch_csv(
    job_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str, Form(min_length=1, max_length=128)],
    file: Annotated[UploadFile, File()],
) -> Response:
    prediction = await _predict_batch(
        job_id=job_id,
        current_user=current_user,
        db=db,
        idempotency_key=idempotency_key,
        file=file,
    )
    content = pd.DataFrame(prediction.rows).to_csv(index=False).encode()
    return Response(
        content=content,
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="predictions-job-{job_id}.csv"',
            "X-Tabby-Price": str(prediction.price),
        },
    )


@router.get("/jobs/{job_id}/model")
def download_model(
    job_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    try:
        export = InferenceService(db).export_model(
            user_id=current_user.id,
            job_id=job_id,
        )
    except InsufficientBalanceError as exc:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=str(exc),
        ) from exc
    except InferenceError as exc:
        raise _inference_http_exception(exc) from exc

    return Response(
        content=export.content,
        media_type=export.artifact.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{export.artifact.filename}"',
            "X-Tabby-Price": str(export.price),
            "X-Tabby-Checksum-SHA256": export.artifact.checksum_sha256,
        },
    )


async def _predict_batch(
    *,
    job_id: int,
    current_user: User,
    db: Session,
    idempotency_key: str,
    file: UploadFile,
):
    content = await file.read()
    try:
        return InferenceService(db).predict_batch(
            user_id=current_user.id,
            job_id=job_id,
            filename=file.filename or "",
            content=content,
            idempotency_key=idempotency_key,
        )
    except InsufficientBalanceError as exc:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=str(exc),
        ) from exc
    except InferenceError as exc:
        raise _inference_http_exception(exc) from exc


def _inference_http_exception(exc: InferenceError) -> HTTPException:
    detail = str(exc)
    status_code = (
        status.HTTP_404_NOT_FOUND
        if detail in {"Training job not found", "Dataset not found", "Model artifact not found"}
        else status.HTTP_400_BAD_REQUEST
    )
    return HTTPException(status_code=status_code, detail=detail)
