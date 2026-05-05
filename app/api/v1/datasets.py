from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.datasets import DatasetAnalyzeResponse, DatasetCreateResponse
from app.services.datasets import (
    DatasetAnalyzer,
    DatasetAnalyzeError,
    DatasetPersistenceService,
    MAX_DATASET_UPLOAD_BYTES,
    UnsupportedDatasetFileTypeError,
)

router = APIRouter(prefix="/datasets", tags=["datasets"])


@router.post("", response_model=DatasetCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_dataset(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
) -> DatasetCreateResponse:
    content = await file.read()
    if len(content) > MAX_DATASET_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Dataset file exceeds the 10 MB upload limit",
        )

    try:
        dataset = DatasetPersistenceService(db).create_dataset(
            current_user.id,
            file.filename or "",
            content,
        )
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

    return DatasetCreateResponse(
        dataset_id=dataset.id,
        filename=dataset.filename,
        file_type=dataset.file_type,
        sheet_name=dataset.sheet_name,
        row_count=dataset.row_count,
        column_count=dataset.column_count,
        columns=dataset.columns,
        target_options=dataset.target_options,
        preview=dataset.preview,
    )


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
