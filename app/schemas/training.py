from typing import Any

from pydantic import BaseModel, Field


class TaskEnqueueResponse(BaseModel):
    task_id: str


class FakeTrainingRequest(BaseModel):
    dataset_id: str = Field(min_length=1)
    target_column: str = Field(min_length=1)


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str
    result: Any | None = None
    error: str | None = None
