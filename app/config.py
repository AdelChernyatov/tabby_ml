from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_env: str = "local"
    app_role: str = "app"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    log_level: str = "INFO"
    log_format: str = "json"

    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_user: str = "tabby"
    postgres_password: str = "tabby"
    postgres_db: str = "tabby_ml"
    database_url: str | None = None

    redis_host: str = "redis"
    redis_port: int = 6379
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None

    minio_host: str = "minio"
    minio_api_port: int = 9000
    minio_console_port: int = 9001
    minio_root_user: str = "minioadmin"
    minio_root_password: str = "minioadmin"
    minio_bucket_name: str = "tabby-ml"

    worker_poll_interval: int = 10

    auth_secret_key: str = "change-me-in-local-env"
    auth_access_token_expire_minutes: int = 60

    signup_bonus_credits: int = 1000
    billing_test_mode: bool = True
    promo_seed_codes: str = ""

    model_config = {
        "env_file": ".env",
        "case_sensitive": False,
    }

    @property
    def sqlalchemy_database_url(self) -> str:
        if self.database_url:
            return self.database_url

        return (
            "postgresql+psycopg://"
            f"{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def resolved_celery_broker_url(self) -> str:
        if self.celery_broker_url:
            return self.celery_broker_url
        return f"redis://{self.redis_host}:{self.redis_port}/0"

    @property
    def resolved_celery_result_backend(self) -> str:
        if self.celery_result_backend:
            return self.celery_result_backend
        return f"redis://{self.redis_host}:{self.redis_port}/1"


settings = Settings()
