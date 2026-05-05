from typing import Any

from pydantic import BaseModel


class DatasetColumnProfile(BaseModel):
    name: str
    inferred_dtype: str
    nullable: bool
    missing_count: int


class DatasetAnalyzeResponse(BaseModel):
    filename: str
    file_type: str
    sheet_name: str | None = None
    row_count: int
    column_count: int
    columns: list[DatasetColumnProfile]
    target_options: list[str]
    preview: list[dict[str, Any]]
