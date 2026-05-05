from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.dataset import Dataset


class DatasetRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(
        self,
        *,
        user_id: int,
        filename: str,
        file_type: str,
        sheet_name: str | None,
        object_key: str,
        row_count: int,
        column_count: int,
        columns: list[dict],
        target_options: list[str],
        preview: list[dict],
    ) -> Dataset:
        dataset = Dataset(
            user_id=user_id,
            filename=filename,
            file_type=file_type,
            sheet_name=sheet_name,
            object_key=object_key,
            row_count=row_count,
            column_count=column_count,
            columns=columns,
            target_options=target_options,
            preview=preview,
        )
        self.db.add(dataset)
        self.db.commit()
        self.db.refresh(dataset)
        return dataset

    def get_by_id(self, dataset_id: int) -> Dataset | None:
        return self.db.get(Dataset, dataset_id)

    def get_owned(self, dataset_id: int, user_id: int) -> Dataset | None:
        stmt = select(Dataset).where(
            Dataset.id == dataset_id,
            Dataset.user_id == user_id,
        )
        return self.db.execute(stmt).scalar_one_or_none()
