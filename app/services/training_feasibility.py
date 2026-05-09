from dataclasses import dataclass
from math import ceil
from typing import Any

import pandas as pd
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.metrics import f1_score, mean_squared_error
from sklearn.model_selection import train_test_split

from app.models.dataset import Dataset
from app.services.datasets import DatasetAnalyzer
from app.services.model_training import ModelTrainingRunner
from app.services.storage import ObjectStorageService

FEASIBILITY_BASE_SMALL_SAMPLE_SIZE = 20
FEASIBILITY_BASE_LARGE_SAMPLE_SIZE = 50
FEASIBILITY_CLASSIFICATION_SMALL_ROWS_PER_CLASS = 2
FEASIBILITY_CLASSIFICATION_LARGE_ROWS_PER_CLASS = 5
FEASIBILITY_CLASSIFICATION_MIN_ROWS_PER_CLASS = 6
FEASIBILITY_TEST_SIZE = 0.2
FEASIBILITY_MIN_ROWS = 63
FEASIBILITY_MIN_BASELINE_GAIN = 0.05
FEASIBILITY_MIN_LEARNING_GAIN = 0.02
FEASIBILITY_CLASSIFICATION_HIGH_CARDINALITY_RATIO = 0.2
FEASIBILITY_CLASSIFICATION_ALMOST_UNIQUE_RATIO = 0.8


class TrainingFeasibilityError(ValueError):
    """Raised when a feasibility probe cannot be computed."""


@dataclass(frozen=True)
class TrainingFeasibilityModelResult:
    task_type: str
    model_type: str
    metric_name: str
    baseline_score: float
    small_sample_score: float
    large_sample_score: float
    improvement_over_baseline: float
    learning_gain: float
    passed: bool
    reason: str


@dataclass(frozen=True)
class TrainingFeasibilityReport:
    feasible: bool
    task_type: str
    target_column: str
    row_count: int
    evaluation_rows: int
    small_sample_size: int
    large_sample_size: int
    min_baseline_gain: float
    min_learning_gain: float
    models: list[TrainingFeasibilityModelResult]
    reason: str


class TrainingFeasibilityService:
    def __init__(
        self,
        storage: ObjectStorageService | None = None,
        analyzer: DatasetAnalyzer | None = None,
    ) -> None:
        self.storage = storage or ObjectStorageService()
        self.analyzer = analyzer or DatasetAnalyzer()
        self.runner = ModelTrainingRunner(
            db=None,
            storage=self.storage,
            analyzer=self.analyzer,
        )

    def probe(
        self,
        *,
        dataset: Dataset,
        target_column: str,
        task_type: str,
        model_types: list[str],
        random_state: int,
    ) -> TrainingFeasibilityReport:
        content = self.storage.get_bytes(dataset.object_key)
        _file_type, dataframe, _sheet_name = self.analyzer.load_dataframe(
            dataset.filename,
            content,
        )
        dataframe = self._validate_dataframe(dataframe, target_column, task_type)

        features = dataframe.drop(columns=[target_column])
        target = dataframe[target_column]
        small_sample_size, large_sample_size, test_size = self._build_probe_plan(
            dataframe,
            target,
            task_type,
        )
        stratify = target if task_type == "classification" else None
        train_features, eval_features, train_target, eval_target = train_test_split(
            features,
            target,
            test_size=test_size,
            random_state=random_state,
            stratify=stratify,
        )

        if len(train_features) < large_sample_size:
            raise TrainingFeasibilityError(
                "Dataset does not leave enough training rows after holdout split. "
                f"Required at least {large_sample_size} training rows, got "
                f"{len(train_features)}"
            )

        results = [
            self._probe_model(
                model_type=model_type,
                task_type=task_type,
                train_features=train_features,
                eval_features=eval_features,
                train_target=train_target,
                eval_target=eval_target,
                small_sample_size=small_sample_size,
                large_sample_size=large_sample_size,
                random_state=random_state,
            )
            for model_type in model_types
        ]
        feasible = any(result.passed for result in results)
        reason = (
            "Feasibility probe passed"
            if feasible
            else "No probed model improved enough over baseline"
        )
        return TrainingFeasibilityReport(
            feasible=feasible,
            task_type=task_type,
            target_column=target_column,
            row_count=int(dataframe.shape[0]),
            evaluation_rows=int(len(eval_features)),
            small_sample_size=small_sample_size,
            large_sample_size=large_sample_size,
            min_baseline_gain=FEASIBILITY_MIN_BASELINE_GAIN,
            min_learning_gain=FEASIBILITY_MIN_LEARNING_GAIN,
            models=results,
            reason=reason,
        )

    def _validate_dataframe(
        self,
        dataframe: pd.DataFrame,
        target_column: str,
        task_type: str,
    ) -> pd.DataFrame:
        if target_column not in dataframe.columns:
            raise TrainingFeasibilityError("Target column does not exist in dataset")

        if dataframe.shape[0] < FEASIBILITY_MIN_ROWS:
            raise TrainingFeasibilityError(
                f"Dataset must contain at least {FEASIBILITY_MIN_ROWS} rows "
                "for a feasibility probe"
            )

        features = dataframe.drop(columns=[target_column])
        if features.shape[1] == 0:
            raise TrainingFeasibilityError(
                "Dataset must contain at least one feature column"
            )

        if features.isna().any().any():
            raise TrainingFeasibilityError(
                "Feature columns cannot contain missing values"
            )

        target = dataframe[target_column]
        if target.isna().any():
            raise TrainingFeasibilityError("Target column cannot contain missing values")

        if task_type == "regression":
            if not pd.api.types.is_numeric_dtype(target):
                raise TrainingFeasibilityError(
                    "Regression target column must be numeric"
                )
            if float(target.var()) == 0.0:
                raise TrainingFeasibilityError(
                    "Regression target column must not be constant"
                )
            return dataframe

        if task_type != "classification":
            raise TrainingFeasibilityError(f"Unsupported task type: {task_type}")

        class_count = int(target.nunique())
        unique_ratio = class_count / int(dataframe.shape[0])
        if unique_ratio >= FEASIBILITY_CLASSIFICATION_ALMOST_UNIQUE_RATIO:
            if pd.api.types.is_numeric_dtype(target):
                raise TrainingFeasibilityError(
                    "Classification target looks numeric and almost unique per row. "
                    "Choose regression if this is a continuous outcome; otherwise "
                    "select a repeated class label"
                )
            raise TrainingFeasibilityError(
                "Classification target is almost unique per row and is not suitable "
                "as a class label"
            )

        if (
            pd.api.types.is_numeric_dtype(target)
            and unique_ratio > FEASIBILITY_CLASSIFICATION_HIGH_CARDINALITY_RATIO
        ):
            raise TrainingFeasibilityError(
                "Classification target appears numeric and high-cardinality. "
                "Choose regression for this target"
            )

        if class_count < 2:
            raise TrainingFeasibilityError(
                "Classification target column must contain at least two classes"
            )

        min_class_count = int(target.value_counts().min())
        if min_class_count < FEASIBILITY_CLASSIFICATION_MIN_ROWS_PER_CLASS:
            raise TrainingFeasibilityError(
                "Each classification class must contain at least "
                f"{FEASIBILITY_CLASSIFICATION_MIN_ROWS_PER_CLASS} rows for a "
                "feasibility probe"
            )
        return dataframe

    def _build_probe_plan(
        self,
        dataframe: pd.DataFrame,
        target: pd.Series,
        task_type: str,
    ) -> tuple[int, int, float | int]:
        if task_type == "regression":
            return (
                FEASIBILITY_BASE_SMALL_SAMPLE_SIZE,
                FEASIBILITY_BASE_LARGE_SAMPLE_SIZE,
                FEASIBILITY_TEST_SIZE,
            )

        class_count = int(target.nunique())
        small_sample_size = max(
            FEASIBILITY_BASE_SMALL_SAMPLE_SIZE,
            class_count * FEASIBILITY_CLASSIFICATION_SMALL_ROWS_PER_CLASS,
        )
        large_sample_size = max(
            FEASIBILITY_BASE_LARGE_SAMPLE_SIZE,
            class_count * FEASIBILITY_CLASSIFICATION_LARGE_ROWS_PER_CLASS,
        )
        evaluation_rows = max(
            ceil(int(dataframe.shape[0]) * FEASIBILITY_TEST_SIZE),
            class_count,
        )
        required_rows = large_sample_size + evaluation_rows
        if int(dataframe.shape[0]) < required_rows:
            raise TrainingFeasibilityError(
                "Dataset does not contain enough rows for this many classes. "
                f"Required at least {required_rows} rows for {class_count} classes "
                f"({large_sample_size} training rows and {evaluation_rows} "
                "holdout rows)"
            )
        return small_sample_size, large_sample_size, evaluation_rows

    def _probe_model(
        self,
        *,
        model_type: str,
        task_type: str,
        train_features: pd.DataFrame,
        eval_features: pd.DataFrame,
        train_target: pd.Series,
        eval_target: pd.Series,
        small_sample_size: int,
        large_sample_size: int,
        random_state: int,
    ) -> TrainingFeasibilityModelResult:
        small_features, _unused_features, small_target, _unused_target = (
            self._sample_training_rows(
                features=train_features,
                target=train_target,
                sample_size=small_sample_size,
                random_state=random_state,
                task_type=task_type,
            )
        )
        large_features, _unused_features, large_target, _unused_target = (
            self._sample_training_rows(
                features=train_features,
                target=train_target,
                sample_size=large_sample_size,
                random_state=random_state,
                task_type=task_type,
            )
        )

        baseline_score = self._baseline_score(
            task_type=task_type,
            train_target=large_target,
            eval_target=eval_target,
        )
        small_score = self._model_score(
            model_type=model_type,
            task_type=task_type,
            train_features=small_features,
            train_target=small_target,
            eval_features=eval_features,
            eval_target=eval_target,
            random_state=random_state,
        )
        large_score = self._model_score(
            model_type=model_type,
            task_type=task_type,
            train_features=large_features,
            train_target=large_target,
            eval_features=eval_features,
            eval_target=eval_target,
            random_state=random_state,
        )

        improvement = large_score - baseline_score
        learning_gain = large_score - small_score
        passed = improvement >= FEASIBILITY_MIN_BASELINE_GAIN and (
            learning_gain >= FEASIBILITY_MIN_LEARNING_GAIN
            or small_score - baseline_score >= FEASIBILITY_MIN_BASELINE_GAIN
        )
        reason = (
            "Model improved enough over baseline"
            if passed
            else "Model did not improve enough over baseline"
        )
        return TrainingFeasibilityModelResult(
            task_type=task_type,
            model_type=model_type,
            metric_name=self._metric_name(task_type),
            baseline_score=float(baseline_score),
            small_sample_score=float(small_score),
            large_sample_score=float(large_score),
            improvement_over_baseline=float(improvement),
            learning_gain=float(learning_gain),
            passed=passed,
            reason=reason,
        )

    def _sample_training_rows(
        self,
        *,
        features: pd.DataFrame,
        target: pd.Series,
        sample_size: int,
        random_state: int,
        task_type: str,
    ) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
        if sample_size >= len(features):
            return (
                features,
                features.iloc[0:0],
                target,
                target.iloc[0:0],
            )

        stratify = target if task_type == "classification" else None
        return train_test_split(
            features,
            target,
            train_size=sample_size,
            random_state=random_state,
            stratify=stratify,
        )

    def _baseline_score(
        self,
        *,
        task_type: str,
        train_target: pd.Series,
        eval_target: pd.Series,
    ) -> float:
        if task_type == "classification":
            baseline = DummyClassifier(strategy="most_frequent")
            baseline.fit([[0]] * len(train_target), train_target)
            predictions = baseline.predict([[0]] * len(eval_target))
            return float(
                f1_score(eval_target, predictions, average="macro", zero_division=0)
            )
        return 0.0

    def _model_score(
        self,
        *,
        model_type: str,
        task_type: str,
        train_features: pd.DataFrame,
        train_target: pd.Series,
        eval_features: pd.DataFrame,
        eval_target: pd.Series,
        random_state: int,
    ) -> float:
        numeric_features, categorical_features = self.runner._split_feature_columns(
            train_features
        )
        preprocessor = self.runner._build_feature_preprocessor(
            numeric_features,
            categorical_features,
        )
        prepared_train = preprocessor.fit_transform(train_features)
        prepared_eval = preprocessor.transform(eval_features)

        model = self.runner._build_model(model_type, task_type, random_state)
        model.fit(prepared_train, train_target)
        predictions = model.predict(prepared_eval)

        if task_type == "classification":
            return float(
                f1_score(eval_target, predictions, average="macro", zero_division=0)
            )
        return self._relative_rmse_reduction(train_target, eval_target, predictions)

    def _relative_rmse_reduction(
        self,
        train_target: pd.Series,
        eval_target: pd.Series,
        predictions: Any,
    ) -> float:
        baseline = DummyRegressor(strategy="mean")
        baseline.fit([[0]] * len(train_target), train_target)
        baseline_predictions = baseline.predict([[0]] * len(eval_target))
        baseline_rmse = float(
            mean_squared_error(eval_target, baseline_predictions) ** 0.5
        )
        if baseline_rmse == 0.0:
            return 0.0

        model_rmse = float(mean_squared_error(eval_target, predictions) ** 0.5)
        return 1.0 - (model_rmse / baseline_rmse)

    def _metric_name(self, task_type: str) -> str:
        if task_type == "classification":
            return "f1_macro"
        return "relative_rmse_reduction"
