import time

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
