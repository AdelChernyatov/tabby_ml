from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.api.deps import get_current_user
from app.models.user import User
from app.schemas.datasets import DatasetAnalyzeResponse
from app.services.datasets import (
    DatasetAnalyzer,
    DatasetAnalyzeError,
    MAX_DATASET_UPLOAD_BYTES,
    UnsupportedDatasetFileTypeError,
)

router = APIRouter(prefix="/datasets", tags=["datasets"])


@router.post("/analyze", response_model=DatasetAnalyzeResponse)
async def analyze_dataset(
    current_user: Annotated[User, Depends(get_current_user)],
    file: Annotated[UploadFile, File()],
) -> DatasetAnalyzeResponse:
    del current_user

    content = await file.read()
    if len(content) > MAX_DATASET_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Dataset file exceeds the 10 MB upload limit",
        )

    try:
        analysis = DatasetAnalyzer().analyze(file.filename or "", content)
    except UnsupportedDatasetFileTypeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except DatasetAnalyzeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return DatasetAnalyzeResponse.model_validate(analysis, from_attributes=True)
