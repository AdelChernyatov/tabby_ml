from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models.training_job import TrainingJob
from app.repositories.datasets import DatasetRepository
from app.repositories.training_jobs import TrainingJobRepository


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
        dataset = self.datasets.get_owned(dataset_id, user_id)
        if dataset is None:
            raise TrainingRequestError("Dataset not found")

        if target_column not in dataset.target_options:
            raise TrainingRequestError("Target column does not exist in dataset")

        job = self.jobs.create(
            user_id=user_id,
            dataset_id=dataset_id,
            task_type=task_type,
            model_type=model_type,
            target_column=target_column,
            test_size=test_size,
            random_state=random_state,
        )

        from app.workers.tasks import train_model

        task = train_model.delay(job.id)
        return self.jobs.set_task_id(job, task.id)

    def get_owned_job(self, job_id: int, user_id: int) -> TrainingJob:
        job = self.jobs.get_owned(job_id, user_id)
        if job is None:
            raise TrainingRequestError("Training job not found")
        return job
