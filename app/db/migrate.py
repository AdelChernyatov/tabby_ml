import logging

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.core.config import settings
from app.db.session import engine

logger = logging.getLogger(__name__)

BASELINE_REVISION = "20260509_0001"
HEAD_REVISION = "head"


def main() -> None:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", settings.sqlalchemy_database_url)
    _stamp_existing_local_schema(config)
    command.upgrade(config, HEAD_REVISION)


def _stamp_existing_local_schema(config: Config) -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "alembic_version" in tables:
        return

    app_tables = {
        "users",
        "datasets",
        "training_jobs",
        "wallets",
        "ledger_entries",
        "promo_codes",
        "promo_redemptions",
    }
    if not tables.intersection(app_tables):
        return

    revision = HEAD_REVISION if "model_artifacts" in tables else BASELINE_REVISION
    logger.warning(
        "stamping existing local schema before alembic upgrade",
        extra={"revision": revision, "table_count": len(tables)},
    )
    command.stamp(config, revision)


if __name__ == "__main__":
    main()
