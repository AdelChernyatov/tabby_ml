from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models.training_job import TrainingJob
from app.repositories.datasets import DatasetRepository
from app.repositories.training_jobs import TrainingJobRepository
from app.services.billing import (
    BillingService,
    RelatedEntity,
    calculate_training_price,
)


class TrainingRequestError(ValueError):
    """Raised when a training request is invalid for the current user."""


@dataclass(frozen=True)
class TrainingModelSpec:
    task_type: str
    model_type: str


TRAINING_MODEL_SPECS = {
    ("regression", "linreg"): TrainingModelSpec("regression", "linreg"),
    ("regression", "randomforest"): TrainingModelSpec("regression", "randomforest"),
    ("regression", "catboost"): TrainingModelSpec("regression", "catboost"),
    ("classification", "logreg"): TrainingModelSpec("classification", "logreg"),
    ("classification", "randomforest"): TrainingModelSpec(
        "classification",
        "randomforest",
    ),
    ("classification", "catboost"): TrainingModelSpec(
        "classification",
        "catboost",
    ),
}


class TrainingService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.datasets = DatasetRepository(db)
        self.jobs = TrainingJobRepository(db)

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
