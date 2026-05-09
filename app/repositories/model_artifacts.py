from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.model_artifact import ModelArtifact

PIPELINE_JOBLIB_ARTIFACT_TYPE = "pipeline_joblib"


class ModelArtifactRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(
        self,
        *,
        user_id: int,
        training_job_id: int,
        object_key: str,
        filename: str,
        content_type: str,
        artifact_type: str,
        status: str,
        size_bytes: int,
        checksum_sha256: str,
        commit: bool = True,
    ) -> ModelArtifact:
        artifact = ModelArtifact(
            user_id=user_id,
            training_job_id=training_job_id,
            object_key=object_key,
            filename=filename,
            content_type=content_type,
            artifact_type=artifact_type,
            status=status,
            size_bytes=size_bytes,
            checksum_sha256=checksum_sha256,
        )
        self.db.add(artifact)
        if commit:
            self.db.commit()
            self.db.refresh(artifact)
        else:
            self.db.flush()
        return artifact

    def get_active_for_job(
        self,
        *,
        training_job_id: int,
        artifact_type: str = PIPELINE_JOBLIB_ARTIFACT_TYPE,
    ) -> ModelArtifact | None:
        return self.db.scalar(
            select(ModelArtifact).where(
                ModelArtifact.training_job_id == training_job_id,
                ModelArtifact.artifact_type == artifact_type,
                ModelArtifact.status == "active",
            )
        )
