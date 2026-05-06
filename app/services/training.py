from hashlib import sha256

from sqlalchemy.orm import Session

from app.models.training_job import TrainingJob
from app.repositories.datasets import DatasetRepository
from app.repositories.training_jobs import TrainingJobRepository
from app.services.billing import (
    BillingService,
    RelatedEntity,
    calculate_feasibility_probe_price,
    calculate_training_price,
)
from app.services.datasets import DatasetAnalyzer
from app.services.model_catalog import TRAINING_MODEL_SPECS
from app.services.storage import ObjectStorageService
from app.services.training_feasibility import (
    TrainingFeasibilityError,
    TrainingFeasibilityReport,
    TrainingFeasibilityService,
)


class TrainingRequestError(ValueError):
    """Raised when a training request is invalid for the current user."""


class TrainingService:
    def __init__(
        self,
        db: Session,
        storage: ObjectStorageService | None = None,
        analyzer: DatasetAnalyzer | None = None,
    ) -> None:
        self.db = db
        self.datasets = DatasetRepository(db)
        self.jobs = TrainingJobRepository(db)
        self.storage = storage or ObjectStorageService()
        self.analyzer = analyzer or DatasetAnalyzer()

    def run_feasibility_probe(
        self,
        *,
        user_id: int,
        dataset_id: int,
        target_column: str,
        task_type: str,
        model_types: list[str] | None,
        random_state: int,
        charge: bool = True,
    ) -> TrainingFeasibilityReport:
        dataset = self.datasets.get_owned(dataset_id, user_id)
        if dataset is None:
            raise TrainingRequestError("Dataset not found")

        if target_column not in dataset.target_options:
            raise TrainingRequestError("Target column does not exist in dataset")

        resolved_model_types = self._resolve_model_types(task_type, model_types)
        try:
            report = TrainingFeasibilityService(
                storage=self.storage,
                analyzer=self.analyzer,
            ).probe(
                dataset=dataset,
                target_column=target_column,
                task_type=task_type,
                model_types=resolved_model_types,
                random_state=random_state,
            )
        except TrainingFeasibilityError as exc:
            raise TrainingRequestError(str(exc)) from exc

        if charge:
            BillingService(self.db).charge(
                user_id,
                calculate_feasibility_probe_price(),
                "feasibility_probe_charge",
                self._feasibility_related_entity(
                    dataset_id=dataset_id,
                    target_column=target_column,
                    task_type=task_type,
                ),
            )
        return report

    def enqueue_training_job(
        self,
        *,
        user_id: int,
        dataset_id: int,
        target_column: str,
        test_size: float,
        random_state: int,
        task_type: str,
        model_type: str,
    ) -> TrainingJob:
        if (task_type, model_type) not in TRAINING_MODEL_SPECS:
            raise TrainingRequestError(
                f"Unsupported training model: {task_type}/{model_type}"
            )

        dataset = self.datasets.get_owned(dataset_id, user_id)
        if dataset is None:
            raise TrainingRequestError("Dataset not found")

        if target_column not in dataset.target_options:
            raise TrainingRequestError("Target column does not exist in dataset")

        feasibility_report = self.run_feasibility_probe(
            user_id=user_id,
            dataset_id=dataset_id,
            target_column=target_column,
            task_type=task_type,
            model_types=[model_type],
            random_state=random_state,
            charge=False,
        )
        if not feasibility_report.feasible:
            BillingService(self.db).charge(
                user_id,
                calculate_feasibility_probe_price(),
                "feasibility_probe_charge",
                self._feasibility_related_entity(
                    dataset_id=dataset_id,
                    target_column=target_column,
                    task_type=task_type,
                ),
            )
            raise TrainingRequestError(feasibility_report.reason)

        training_price = calculate_training_price(
            task_type=task_type,
            model_type=model_type,
            row_count=dataset.row_count,
            column_count=dataset.column_count,
        )

        try:
            job = self.jobs.create(
                user_id=user_id,
                dataset_id=dataset_id,
                task_type=task_type,
                model_type=model_type,
                target_column=target_column,
                test_size=test_size,
                random_state=random_state,
                commit=False,
            )
            BillingService(self.db).charge(
                user_id,
                calculate_feasibility_probe_price(),
                "feasibility_probe_charge",
                self._feasibility_related_entity(
                    dataset_id=dataset_id,
                    target_column=target_column,
                    task_type=task_type,
                ),
                commit=False,
            )
            BillingService(self.db).charge(
                user_id,
                training_price,
                "training_charge",
                RelatedEntity(entity_type="training_job", entity_id=str(job.id)),
                commit=False,
            )
            self.db.commit()
            self.db.refresh(job)
        except Exception:
            self.db.rollback()
            raise

        from app.workers.tasks import train_model

        task = train_model.delay(job.id)
        return self.jobs.set_task_id(job, task.id)

    def get_owned_job(self, job_id: int, user_id: int) -> TrainingJob:
        job = self.jobs.get_owned(job_id, user_id)
        if job is None:
            raise TrainingRequestError("Training job not found")
        return job

    def _resolve_model_types(
        self,
        task_type: str,
        model_types: list[str] | None,
    ) -> list[str]:
        if task_type not in {"regression", "classification"}:
            raise TrainingRequestError(f"Unsupported task type: {task_type}")

        if model_types is None:
            return [
                spec.model_type
                for spec in TRAINING_MODEL_SPECS.values()
                if spec.task_type == task_type
            ]

        resolved = []
        for model_type in model_types:
            if (task_type, model_type) not in TRAINING_MODEL_SPECS:
                raise TrainingRequestError(
                    f"Unsupported training model: {task_type}/{model_type}"
                )
            resolved.append(model_type)
        if not resolved:
            raise TrainingRequestError("At least one model type is required")
        return resolved

    def _feasibility_related_entity(
        self,
        *,
        dataset_id: int,
        target_column: str,
        task_type: str,
    ) -> RelatedEntity:
        raw_key = f"{dataset_id}\0{target_column}\0{task_type}"
        return RelatedEntity(
            entity_type="training_feasibility_probe",
            entity_id=sha256(raw_key.encode()).hexdigest(),
        )
