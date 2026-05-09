from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from typing import Any

import joblib
import pandas as pd
from catboost import CatBoostClassifier, CatBoostRegressor
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    r2_score,
    recall_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sqlalchemy.orm import Session

from app.models.dataset import Dataset
from app.models.training_job import TrainingJob
from app.services.datasets import DatasetAnalyzer
from app.services.storage import ObjectStorageService


class ModelTrainingError(ValueError):
    """Raised when a model cannot be trained from a persisted dataset."""


@dataclass(frozen=True)
class TrainingRunResult:
    metrics: dict[str, Any]
    artifact_bytes: bytes
    artifact_size_bytes: int
    artifact_checksum_sha256: str


def _to_tfidf_text(value: Any) -> str:
    text = str(value).strip()
    if not text:
        return "__blank__"
    return text


class ModelTrainingRunner:
    def __init__(
        self,
        db: Session | None,
        storage: ObjectStorageService | None = None,
        analyzer: DatasetAnalyzer | None = None,
    ) -> None:
        self.db = db
        self.storage = storage or ObjectStorageService()
        self.analyzer = analyzer or DatasetAnalyzer()

    def train(self, job: TrainingJob, dataset: Dataset) -> dict[str, Any]:
        return self.train_with_artifact(job, dataset).metrics

    def train_with_artifact(
        self,
        job: TrainingJob,
        dataset: Dataset,
    ) -> TrainingRunResult:
        content = self.storage.get_bytes(dataset.object_key)
        _file_type, dataframe, _sheet_name = self.analyzer.load_dataframe(
            dataset.filename,
            content,
        )
        dataframe = self._validate_dataframe(dataframe, job)

        features = dataframe.drop(columns=[job.target_column])
        target = dataframe[job.target_column]
        train_features, test_features, train_target, test_target = train_test_split(
            features,
            target,
            test_size=job.test_size,
            random_state=job.random_state,
        )

        numeric_features, categorical_features = self._split_feature_columns(features)
        preprocessor = self._build_feature_preprocessor(
            numeric_features,
            categorical_features,
        )
        model = self._build_model(job.model_type, job.task_type, job.random_state)
        pipeline = Pipeline(
            [
                ("preprocessor", preprocessor),
                ("model", model),
            ]
        )
        pipeline.fit(train_features, train_target)
        predictions = pipeline.predict(test_features)

        if job.task_type == "regression":
            metrics = self._regression_metrics(test_target, predictions)
        else:
            metrics = self._classification_metrics(test_target, predictions)

        artifact_bytes = self._serialize_pipeline(pipeline)
        return TrainingRunResult(
            metrics=metrics,
            artifact_bytes=artifact_bytes,
            artifact_size_bytes=len(artifact_bytes),
            artifact_checksum_sha256=sha256(artifact_bytes).hexdigest(),
        )

    def _validate_dataframe(
        self,
        dataframe: pd.DataFrame,
        job: TrainingJob,
    ) -> pd.DataFrame:
        if job.target_column not in dataframe.columns:
            raise ModelTrainingError("Target column does not exist in dataset")

        if dataframe.shape[0] < 2:
            raise ModelTrainingError("Dataset must contain at least two rows")

        features = dataframe.drop(columns=[job.target_column])
        if features.shape[1] == 0:
            raise ModelTrainingError("Dataset must contain at least one feature column")

        if features.isna().any().any():
            raise ModelTrainingError("Feature columns cannot contain missing values")

        target = dataframe[job.target_column]
        if target.isna().any():
            raise ModelTrainingError("Target column cannot contain missing values")

        if job.task_type == "regression" and not pd.api.types.is_numeric_dtype(target):
            raise ModelTrainingError("Regression target column must be numeric")

        if job.task_type == "classification" and int(target.nunique()) < 2:
            raise ModelTrainingError(
                "Classification target column must contain at least two classes"
            )

        return dataframe

    def _split_feature_columns(
        self,
        features: pd.DataFrame,
    ) -> tuple[list[str], list[str]]:
        numeric_features = [
            str(column)
            for column in features.columns
            if pd.api.types.is_numeric_dtype(features[column])
        ]
        categorical_features = [
            str(column)
            for column in features.columns
            if not pd.api.types.is_numeric_dtype(features[column])
        ]
        return numeric_features, categorical_features

    def _build_feature_preprocessor(
        self,
        numeric_features: list[str],
        categorical_features: list[str],
    ) -> ColumnTransformer:
        transformers: list[tuple[str, Any, Any]] = []
        if numeric_features:
            transformers.append(("numeric", "passthrough", numeric_features))

        for index, column in enumerate(categorical_features):
            transformers.append(
                (
                    f"tfidf_{index}",
                    TfidfVectorizer(
                        preprocessor=_to_tfidf_text,
                        token_pattern=r"(?u)\b\w+\b",
                    ),
                    column,
                )
            )

        return ColumnTransformer(transformers=transformers)

    def _build_model(self, model_type: str, task_type: str, random_state: int):
        if task_type == "regression" and model_type == "linreg":
            return LinearRegression()
        if task_type == "classification" and model_type == "logreg":
            return LogisticRegression(max_iter=1000)
        if task_type == "regression" and model_type == "randomforest":
            return RandomForestRegressor(n_estimators=100, random_state=random_state)
        if task_type == "classification" and model_type == "randomforest":
            return RandomForestClassifier(n_estimators=100, random_state=random_state)
        if task_type == "regression" and model_type == "catboost":
            return CatBoostRegressor(
                iterations=50,
                random_seed=random_state,
                verbose=False,
                allow_writing_files=False,
            )
        if task_type == "classification" and model_type == "catboost":
            return CatBoostClassifier(
                iterations=50,
                random_seed=random_state,
                verbose=False,
                allow_writing_files=False,
            )
        raise ModelTrainingError(f"Unsupported training model: {task_type}/{model_type}")

    def _serialize_pipeline(self, pipeline: Pipeline) -> bytes:
        buffer = BytesIO()
        joblib.dump(pipeline, buffer)
        return buffer.getvalue()

    def _regression_metrics(self, actual, predicted) -> dict[str, float]:
        return {
            "mae": float(mean_absolute_error(actual, predicted)),
            "rmse": float(mean_squared_error(actual, predicted) ** 0.5),
            "r2": float(r2_score(actual, predicted)),
        }

    def _classification_metrics(self, actual, predicted) -> dict[str, float]:
        return {
            "accuracy": float(accuracy_score(actual, predicted)),
            "precision_macro": float(
                precision_score(actual, predicted, average="macro", zero_division=0)
            ),
            "recall_macro": float(
                recall_score(actual, predicted, average="macro", zero_division=0)
            ),
            "f1_macro": float(
                f1_score(actual, predicted, average="macro", zero_division=0)
            ),
        }
