from sqlalchemy.orm import Session

from app.models.model_artifact import ModelArtifact
from app.models.training_job import TrainingJob
from app.repositories.model_artifacts import (
    PIPELINE_JOBLIB_ARTIFACT_TYPE,
    ModelArtifactRepository,
)
from app.services.storage import ObjectStorageService

MODEL_ARTIFACT_CONTENT_TYPE = "application/octet-stream"


class ModelArtifactService:
    def __init__(
        self,
        db: Session,
        storage: ObjectStorageService | None = None,
    ) -> None:
        self.db = db
        self.storage = storage or ObjectStorageService()
        self.artifacts = ModelArtifactRepository(db)

    def save_pipeline_artifact(
        self,
        *,
        job: TrainingJob,
        content: bytes,
        checksum_sha256: str,
    ) -> ModelArtifact:
        object_key = self.pipeline_object_key(job)
        filename = self.pipeline_filename(job)
        self.storage.put_bytes(
            object_key,
            content,
            content_type=MODEL_ARTIFACT_CONTENT_TYPE,
        )
        return self.artifacts.create(
            user_id=job.user_id,
            training_job_id=job.id,
            object_key=object_key,
            filename=filename,
            content_type=MODEL_ARTIFACT_CONTENT_TYPE,
            artifact_type=PIPELINE_JOBLIB_ARTIFACT_TYPE,
            status="active",
            size_bytes=len(content),
            checksum_sha256=checksum_sha256,
        )

    def get_active_pipeline_artifact(self, job: TrainingJob) -> ModelArtifact | None:
        return self.artifacts.get_active_for_job(training_job_id=job.id)

    def load_artifact_bytes(self, artifact: ModelArtifact) -> bytes:
        return self.storage.get_bytes(artifact.object_key)

    def pipeline_object_key(self, job: TrainingJob) -> str:
        return f"models/{job.user_id}/training-jobs/{job.id}/pipeline.joblib"

    def pipeline_filename(self, job: TrainingJob) -> str:
        return f"tabby-model-job-{job.id}.joblib"
