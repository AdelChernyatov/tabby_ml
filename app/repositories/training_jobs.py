from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.training_job import TrainingJob


class TrainingJobRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(
        self,
        *,
        user_id: int,
        dataset_id: int,
        task_type: str,
        model_type: str,
        target_column: str,
        test_size: float,
        random_state: int,
        commit: bool = True,
    ) -> TrainingJob:
        job = TrainingJob(
            user_id=user_id,
            dataset_id=dataset_id,
            task_type=task_type,
            model_type=model_type,
            target_column=target_column,
            test_size=test_size,
            random_state=random_state,
            status="queued",
        )
        self.db.add(job)
        if commit:
            self.db.commit()
            self.db.refresh(job)
        else:
            self.db.flush()
        return job

    def get_by_id(self, job_id: int) -> TrainingJob | None:
        return self.db.get(TrainingJob, job_id)

    def get_owned(self, job_id: int, user_id: int) -> TrainingJob | None:
        stmt = select(TrainingJob).where(
            TrainingJob.id == job_id,
            TrainingJob.user_id == user_id,
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def set_task_id(self, job: TrainingJob, task_id: str) -> TrainingJob:
        job.task_id = task_id
        self.db.commit()
        self.db.refresh(job)
        return job

    def mark_running(self, job: TrainingJob) -> TrainingJob:
        job.status = "running"
        job.error = None
        self.db.commit()
        self.db.refresh(job)
        return job

    def mark_completed(self, job: TrainingJob, metrics: dict) -> TrainingJob:
        job.status = "completed"
        job.metrics = metrics
        job.error = None
        self.db.commit()
        self.db.refresh(job)
        return job

    def mark_failed(self, job: TrainingJob, error: str) -> TrainingJob:
        job.status = "failed"
        job.error = error[:2048]
        self.db.commit()
        self.db.refresh(job)
        return job
