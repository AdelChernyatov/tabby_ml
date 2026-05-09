from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd
from sqlalchemy.orm import Session

from app.models.dataset import Dataset
from app.repositories.datasets import DatasetRepository
from app.services.storage import ObjectStorageService

MAX_DATASET_UPLOAD_BYTES = 10 * 1024 * 1024
DATASET_PREVIEW_ROWS = 20
SUPPORTED_DATASET_EXTENSIONS = {".csv", ".xlsx"}


class DatasetAnalyzeError(ValueError):
    """Raised when an uploaded dataset cannot be analyzed."""


class UnsupportedDatasetFileTypeError(DatasetAnalyzeError):
    """Raised when an uploaded dataset has an unsupported file extension."""


@dataclass(frozen=True)
class DatasetColumnAnalysis:
    name: str
    inferred_dtype: str
    nullable: bool
    missing_count: int


@dataclass(frozen=True)
class DatasetAnalysis:
    filename: str
    file_type: str
    sheet_name: str | None
    row_count: int
    column_count: int
    columns: list[DatasetColumnAnalysis]
    target_options: list[str]
    preview: list[dict[str, Any]]


class DatasetAnalyzer:
    def analyze(self, filename: str, content: bytes) -> DatasetAnalysis:
        file_type, dataframe, sheet_name = self.load_dataframe(filename, content)
        if dataframe.shape[0] == 0 or dataframe.shape[1] == 0:
            raise DatasetAnalyzeError("Dataset must contain rows and columns")

        dataframe = self._normalize_column_names(dataframe)
        columns = [
            DatasetColumnAnalysis(
                name=column,
                inferred_dtype=str(dataframe[column].dtype),
                nullable=bool(dataframe[column].isna().any()),
                missing_count=int(dataframe[column].isna().sum()),
            )
            for column in dataframe.columns
        ]

        target_options = [column.name for column in columns]
        return DatasetAnalysis(
            filename=filename,
            file_type=file_type.removeprefix("."),
            sheet_name=sheet_name,
            row_count=int(dataframe.shape[0]),
            column_count=int(dataframe.shape[1]),
            columns=columns,
            target_options=target_options,
            preview=self._build_preview(dataframe),
        )

    def load_dataframe(self, filename: str, content: bytes) -> tuple[str, pd.DataFrame, str | None]:
        file_type = self._get_supported_file_type(filename)
        if not content:
            raise DatasetAnalyzeError("Dataset file is empty")

        dataframe, sheet_name = self._read_dataframe(file_type, content)
        return file_type, self._normalize_column_names(dataframe), sheet_name

    def _get_supported_file_type(self, filename: str) -> str:
        file_type = Path(filename).suffix.lower()
        if file_type not in SUPPORTED_DATASET_EXTENSIONS:
            raise UnsupportedDatasetFileTypeError(
                "Only .csv and .xlsx dataset files are supported"
            )
        return file_type

    def _read_dataframe(
        self,
        file_type: str,
        content: bytes,
    ) -> tuple[pd.DataFrame, str | None]:
        buffer = BytesIO(content)
        try:
            if file_type == ".csv":
                return pd.read_csv(buffer), None

            workbook = pd.ExcelFile(buffer)
            if not workbook.sheet_names:
                raise DatasetAnalyzeError("XLSX file does not contain worksheets")

            sheet_name = workbook.sheet_names[0]
            return pd.read_excel(workbook, sheet_name=sheet_name), sheet_name
        except DatasetAnalyzeError:
            raise
        except Exception as exc:
            raise DatasetAnalyzeError("Dataset file could not be parsed") from exc

    def _normalize_column_names(self, dataframe: pd.DataFrame) -> pd.DataFrame:
        normalized = dataframe.copy()
        normalized.columns = [str(column) for column in normalized.columns]
        return normalized

    def _build_preview(self, dataframe: pd.DataFrame) -> list[dict[str, Any]]:
        preview = dataframe.head(DATASET_PREVIEW_ROWS)
        preview = preview.astype(object).where(pd.notna(preview), None)
        return [
            {str(key): self._to_json_safe(value) for key, value in row.items()}
            for row in preview.to_dict(orient="records")
        ]

    def _to_json_safe(self, value: Any) -> Any:
        if value is None:
            return None
        if pd.isna(value):
            return None
        if isinstance(value, pd.Timestamp):
            return value.isoformat()
        if isinstance(value, pd.Timedelta):
            return str(value)
        if hasattr(value, "item"):
            try:
                return value.item()
            except ValueError:
                return value
        return value


class DatasetPersistenceService:
    def __init__(
        self,
        db: Session,
        storage: ObjectStorageService | None = None,
        analyzer: DatasetAnalyzer | None = None,
    ) -> None:
        self.db = db
        self.storage = storage or ObjectStorageService()
        self.analyzer = analyzer or DatasetAnalyzer()

    def create_dataset(self, user_id: int, filename: str, content: bytes) -> Dataset:
        analysis = self.analyzer.analyze(filename, content)
        object_key = self._build_object_key(user_id, filename, analysis.file_type)
        self.storage.put_bytes(
            object_key,
            content,
            content_type=self._content_type_for(analysis.file_type),
        )

        columns = [
            {
                "name": column.name,
                "inferred_dtype": column.inferred_dtype,
                "nullable": column.nullable,
                "missing_count": column.missing_count,
            }
            for column in analysis.columns
        ]
        return DatasetRepository(self.db).create(
            user_id=user_id,
            filename=analysis.filename,
            file_type=analysis.file_type,
            sheet_name=analysis.sheet_name,
            object_key=object_key,
            row_count=analysis.row_count,
            column_count=analysis.column_count,
            columns=columns,
            target_options=analysis.target_options,
            preview=analysis.preview,
        )

    def _build_object_key(self, user_id: int, filename: str, file_type: str) -> str:
        extension = Path(filename).suffix.lower() or f".{file_type}"
        return f"datasets/{user_id}/{uuid4().hex}{extension}"

    def _content_type_for(self, file_type: str) -> str:
        if file_type == "csv":
            return "text/csv"
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
