from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from typing import Any

import joblib
import pandas as pd
from sqlalchemy.orm import Session

from app.models.dataset import Dataset
from app.models.model_artifact import ModelArtifact
from app.models.training_job import TrainingJob
from app.repositories.datasets import DatasetRepository
from app.repositories.training_jobs import TrainingJobRepository
from app.services.billing import (
    BillingService,
    RelatedEntity,
    calculate_batch_inference_price,
    calculate_model_export_price,
    calculate_single_inference_price,
)
from app.services.datasets import DatasetAnalyzer, DatasetAnalyzeError
from app.services.model_artifacts import ModelArtifactService

MAX_BATCH_INFERENCE_BYTES = 10 * 1024 * 1024
MAX_BATCH_INFERENCE_ROWS = 5000


class InferenceError(ValueError):
    """Raised when a prediction request is invalid."""


@dataclass(frozen=True)
class PredictionPayload:
    prediction: Any
    probabilities: dict[str, float] | None = None


@dataclass(frozen=True)
class SinglePrediction:
    job: TrainingJob
    price: int
    result: PredictionPayload


@dataclass(frozen=True)
class BatchPrediction:
    job: TrainingJob
    price: int
    row_count: int
    rows: list[dict[str, Any]]


@dataclass(frozen=True)
class ModelExport:
    job: TrainingJob
    artifact: ModelArtifact
    price: int
    content: bytes


class InferenceService:
    def __init__(
        self,
        db: Session,
        artifact_service: ModelArtifactService | None = None,
        analyzer: DatasetAnalyzer | None = None,
    ) -> None:
        self.db = db
        self.jobs = TrainingJobRepository(db)
        self.datasets = DatasetRepository(db)
        self.artifacts = artifact_service or ModelArtifactService(db)
        self.analyzer = analyzer or DatasetAnalyzer()

    def predict_single(
        self,
        *,
        user_id: int,
        job_id: int,
        features: dict[str, Any],
        idempotency_key: str,
    ) -> SinglePrediction:
        job, dataset, artifact = self._load_ready_job(user_id, job_id)
        frame = self._single_frame(features, dataset, job)
        price = calculate_single_inference_price()
        self._charge_inference(
            user_id=user_id,
            job_id=job.id,
            idempotency_key=idempotency_key,
            request_kind="single",
            price=price,
        )
        pipeline = self._load_pipeline(artifact)
        prediction = self._predict_frame(pipeline, frame, job)[0]
        return SinglePrediction(job=job, price=price, result=prediction)

    def predict_batch(
        self,
        *,
        user_id: int,
        job_id: int,
        filename: str,
        content: bytes,
        idempotency_key: str,
    ) -> BatchPrediction:
        if len(content) > MAX_BATCH_INFERENCE_BYTES:
            raise InferenceError("Batch inference file exceeds the 10 MB upload limit")

        job, dataset, artifact = self._load_ready_job(user_id, job_id)
        try:
            _file_type, frame, _sheet_name = self.analyzer.load_dataframe(
                filename,
                content,
            )
        except DatasetAnalyzeError as exc:
            raise InferenceError(str(exc)) from exc

        if frame.shape[0] == 0:
            raise InferenceError("Batch inference file must contain rows")
        if frame.shape[0] > MAX_BATCH_INFERENCE_ROWS:
            raise InferenceError("Batch inference is limited to 5000 rows")

        frame = self._validate_frame(frame, dataset, job)
        price = calculate_batch_inference_price(int(frame.shape[0]))
        self._charge_inference(
            user_id=user_id,
            job_id=job.id,
            idempotency_key=idempotency_key,
            request_kind="batch",
            price=price,
        )
        pipeline = self._load_pipeline(artifact)
        predictions = self._predict_frame(pipeline, frame, job)
        rows = [
            self._batch_row(source_row, prediction)
            for source_row, prediction in zip(
                self._json_rows(frame),
                predictions,
                strict=True,
            )
        ]
        return BatchPrediction(
            job=job,
            price=price,
            row_count=int(frame.shape[0]),
            rows=rows,
        )

    def export_model(self, *, user_id: int, job_id: int) -> ModelExport:
        job, _dataset, artifact = self._load_ready_job(user_id, job_id)
        price = calculate_model_export_price()
        BillingService(self.db).charge(
            user_id,
            price,
            "model_export_charge",
            RelatedEntity(entity_type="training_job", entity_id=str(job.id)),
        )
        return ModelExport(
            job=job,
            artifact=artifact,
            price=price,
            content=self.artifacts.load_artifact_bytes(artifact),
        )

    def _load_ready_job(
        self,
        user_id: int,
        job_id: int,
    ) -> tuple[TrainingJob, Dataset, ModelArtifact]:
        job = self.jobs.get_owned(job_id, user_id)
        if job is None:
            raise InferenceError("Training job not found")
        if job.status != "completed":
            raise InferenceError("Training job is not completed")

        dataset = self.datasets.get_owned(job.dataset_id, user_id)
        if dataset is None:
            raise InferenceError("Dataset not found")

        artifact = self.artifacts.get_active_pipeline_artifact(job)
        if artifact is None:
            raise InferenceError("Model artifact not found")
        return job, dataset, artifact

    def _single_frame(
        self,
        features: dict[str, Any],
        dataset: Dataset,
        job: TrainingJob,
    ) -> pd.DataFrame:
        return self._validate_frame(pd.DataFrame([features]), dataset, job)

    def _validate_frame(
        self,
        frame: pd.DataFrame,
        dataset: Dataset,
        job: TrainingJob,
    ) -> pd.DataFrame:
        expected_features = self._expected_features(dataset, job)
        normalized = frame.copy()
        normalized.columns = [str(column) for column in normalized.columns]
        if job.target_column in normalized.columns:
            normalized = normalized.drop(columns=[job.target_column])

        missing = [column for column in expected_features if column not in normalized.columns]
        extra = [column for column in normalized.columns if column not in expected_features]
        if missing:
            raise InferenceError(f"Missing feature columns: {', '.join(missing)}")
        if extra:
            raise InferenceError(f"Unknown feature columns: {', '.join(extra)}")

        normalized = normalized[expected_features]
        if normalized.isna().any().any():
            raise InferenceError("Feature values cannot be missing")
        return self._coerce_feature_types(normalized, dataset, expected_features)

    def _coerce_feature_types(
        self,
        frame: pd.DataFrame,
        dataset: Dataset,
        expected_features: list[str],
    ) -> pd.DataFrame:
        coerced = frame.copy()
        column_types = {
            str(column["name"]): str(column.get("inferred_dtype", ""))
            for column in dataset.columns
        }
        for column in expected_features:
            dtype = column_types.get(column, "")
            if self._is_numeric_dtype(dtype):
                try:
                    coerced[column] = pd.to_numeric(coerced[column])
                except Exception as exc:
                    raise InferenceError(
                        f"Feature column must be numeric: {column}"
                    ) from exc
        return coerced

    def _expected_features(self, dataset: Dataset, job: TrainingJob) -> list[str]:
        return [
            str(column["name"])
            for column in dataset.columns
            if str(column["name"]) != job.target_column
        ]

    def _is_numeric_dtype(self, dtype: str) -> bool:
        return any(token in dtype for token in ("int", "float", "double"))

    def _load_pipeline(self, artifact: ModelArtifact):
        content = self.artifacts.load_artifact_bytes(artifact)
        return joblib.load(BytesIO(content))

    def _predict_frame(
        self,
        pipeline,
        frame: pd.DataFrame,
        job: TrainingJob,
    ) -> list[PredictionPayload]:
        labels = pipeline.predict(frame)
        probabilities = None
        if job.task_type == "classification" and hasattr(pipeline, "predict_proba"):
            try:
                probabilities = pipeline.predict_proba(frame)
            except AttributeError:
                probabilities = None

        classes = getattr(pipeline, "classes_", None)
        results = []
        for index, label in enumerate(labels):
            probability_payload = None
            if probabilities is not None and classes is not None:
                probability_payload = {
                    str(class_label): float(value)
                    for class_label, value in zip(classes, probabilities[index], strict=True)
                }
            results.append(
                PredictionPayload(
                    prediction=self._json_safe(label),
                    probabilities=probability_payload,
                )
            )
        return results

    def _batch_row(
        self,
        source_row: dict[str, Any],
        prediction: PredictionPayload,
    ) -> dict[str, Any]:
        row = dict(source_row)
        row["prediction"] = prediction.prediction
        if prediction.probabilities:
            for class_label, probability in prediction.probabilities.items():
                row[f"probability_{class_label}"] = probability
        return row

    def _json_rows(self, frame: pd.DataFrame) -> list[dict[str, Any]]:
        safe = frame.astype(object).where(pd.notna(frame), None)
        return [
            {str(key): self._json_safe(value) for key, value in row.items()}
            for row in safe.to_dict(orient="records")
        ]

    def _json_safe(self, value: Any) -> Any:
        if value is None:
            return None
        if pd.isna(value):
            return None
        if hasattr(value, "item"):
            try:
                return value.item()
            except ValueError:
                return value
        return value

    def _charge_inference(
        self,
        *,
        user_id: int,
        job_id: int,
        idempotency_key: str,
        request_kind: str,
        price: int,
    ) -> None:
        raw_key = f"{job_id}\0{request_kind}\0{idempotency_key}"
        BillingService(self.db).charge(
            user_id,
            price,
            "inference_charge",
            RelatedEntity(
                entity_type="inference_request",
                entity_id=sha256(raw_key.encode()).hexdigest(),
            ),
        )
