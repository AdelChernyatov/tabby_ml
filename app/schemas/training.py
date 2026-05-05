from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TaskEnqueueResponse(BaseModel):
    task_id: str


class FakeTrainingRequest(BaseModel):
    dataset_id: str = Field(min_length=1)
    target_column: str = Field(min_length=1)


class TrainingRequest(BaseModel):
    dataset_id: int = Field(gt=0)
    target_column: str = Field(min_length=1, max_length=255)
    test_size: float = Field(default=0.2, gt=0.0, lt=1.0)
    random_state: int = Field(default=42, ge=0)


class TrainingJobEnqueueResponse(BaseModel):
    job_id: int
    task_id: str
    status: str
    task_type: str
    model_type: str


class TrainingJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: int
    dataset_id: int
    task_id: str | None = None
    task_type: str
    model_type: str
    target_column: str
    test_size: float
    random_state: int
    status: str
    metrics: dict[str, Any] | None = None
    error: str | None = None


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str
    result: Any | None = None
    error: str | None = None
