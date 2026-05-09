from typing import Any

from pydantic import BaseModel, Field


class SinglePredictionRequest(BaseModel):
    idempotency_key: str = Field(min_length=1, max_length=128)
    features: dict[str, Any] = Field(min_length=1)


class PredictionResult(BaseModel):
    prediction: Any
    probabilities: dict[str, float] | None = None


class SinglePredictionResponse(BaseModel):
    job_id: int
    task_type: str
    model_type: str
    target_column: str
    price: int
    result: PredictionResult


class BatchPredictionResponse(BaseModel):
    job_id: int
    task_type: str
    model_type: str
    target_column: str
    row_count: int
    price: int
    predictions: list[dict[str, Any]]
