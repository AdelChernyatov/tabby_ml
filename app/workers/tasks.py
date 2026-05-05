import time

from app.db.session import SessionLocal
from app.repositories.datasets import DatasetRepository
from app.repositories.training_jobs import TrainingJobRepository
from app.workers.celery_app import celery_app


@celery_app.task(name="worker.ping")
def ping() -> dict[str, str]:
    return {"status": "ok"}


@celery_app.task(name="training.fake_train")
def fake_train(dataset_id: str, target_column: str) -> dict[str, int | str]:
    time.sleep(1)
    return {
        "dataset_id": dataset_id,
        "target_column": target_column,
        "status": "completed",
        "model_type": "fake-baseline",
        "accuracy_percent": 91,
    }


@celery_app.task(name="training.train_model")
def train_model(job_id: int) -> dict:
    from app.services.model_training import ModelTrainingRunner

    with SessionLocal() as db:
        jobs = TrainingJobRepository(db)
        datasets = DatasetRepository(db)
        job = jobs.get_by_id(job_id)
        if job is None:
            raise ValueError("Training job not found")

        jobs.mark_running(job)
        dataset = datasets.get_by_id(job.dataset_id)
        if dataset is None:
            error = "Dataset not found"
            jobs.mark_failed(job, error)
            raise ValueError(error)

        try:
            metrics = ModelTrainingRunner(db).train(job, dataset)
        except Exception as exc:
            jobs.mark_failed(job, str(exc))
            raise

        jobs.mark_completed(job, metrics)
        return {
            "job_id": job.id,
            "dataset_id": job.dataset_id,
            "status": "completed",
            "task_type": job.task_type,
            "model_type": job.model_type,
            "metrics": metrics,
        }
