from io import BytesIO

from minio import Minio

from app.core.config import settings


class ObjectStorageService:
    def __init__(self, client: Minio | None = None, bucket_name: str | None = None) -> None:
        self.bucket_name = bucket_name or settings.minio_bucket_name
        self.client = client or Minio(
            f"{settings.minio_host}:{settings.minio_api_port}",
            access_key=settings.minio_root_user,
            secret_key=settings.minio_root_password,
            secure=False,
        )

    def put_bytes(
        self,
        object_key: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> None:
        self.client.put_object(
            self.bucket_name,
            object_key,
            BytesIO(content),
            length=len(content),
            content_type=content_type,
        )

    def get_bytes(self, object_key: str) -> bytes:
        response = self.client.get_object(self.bucket_name, object_key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()
