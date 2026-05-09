import logging
import time

from app.db.session import SessionLocal
from app.repositories.datasets import DatasetRepository
from app.repositories.training_jobs import TrainingJobRepository
from app.services.billing import BillingService, RelatedEntity
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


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
            _refund_training_charge(db, job)
            raise ValueError(error)

        try:
            training_result = ModelTrainingRunner(db).train_with_artifact(job, dataset)
            from app.services.model_artifacts import ModelArtifactService

            ModelArtifactService(db).save_pipeline_artifact(
                job=job,
                content=training_result.artifact_bytes,
                checksum_sha256=training_result.artifact_checksum_sha256,
            )
        except Exception as exc:
            jobs.mark_failed(job, str(exc))
            _refund_training_charge(db, job)
            raise

        jobs.mark_completed(job, training_result.metrics)
        return {
            "job_id": job.id,
            "dataset_id": job.dataset_id,
            "status": "completed",
            "task_type": job.task_type,
            "model_type": job.model_type,
            "metrics": training_result.metrics,
        }


def _refund_training_charge(db, job) -> None:
    related_entity = RelatedEntity(entity_type="training_job", entity_id=str(job.id))
    billing = BillingService(db)
    charge = billing.get_operation(
        user_id=job.user_id,
        operation_type="training_charge",
        related_entity=related_entity,
    )
    if charge is None or charge.direction != "debit":
        return

    try:
        billing.credit(
            job.user_id,
            charge.amount,
            "training_refund",
            related_entity,
        )
    except Exception:
        logger.exception(
            "training refund failed",
            extra={
                "job_id": job.id,
                "user_id": job.user_id,
                "training_charge_id": charge.id,
            },
        )
