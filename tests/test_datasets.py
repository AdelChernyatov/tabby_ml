import asyncio
from io import BytesIO
import unittest

import pandas as pd
from fastapi import HTTPException
from fastapi.routing import APIRoute

from app.api.deps import get_current_user
from app.api.v1.datasets import analyze_dataset, router
from app.services.datasets import (
    DatasetAnalyzer,
    DatasetAnalyzeError,
    MAX_DATASET_UPLOAD_BYTES,
    UnsupportedDatasetFileTypeError,
)


class FakeUploadFile:
    def __init__(self, filename: str, content: bytes) -> None:
        self.filename = filename
        self.content = content

    async def read(self) -> bytes:
        return self.content


class DatasetAnalyzerTestCase(unittest.TestCase):
    def test_valid_csv_returns_profile_and_preview(self) -> None:
        content = b"price,city\n100,Paris\n200,London\n"

        result = DatasetAnalyzer().analyze("sales.csv", content)

        self.assertEqual(result.filename, "sales.csv")
        self.assertEqual(result.file_type, "csv")
        self.assertIsNone(result.sheet_name)
        self.assertEqual(result.row_count, 2)
        self.assertEqual(result.column_count, 2)
        self.assertEqual([column.name for column in result.columns], ["price", "city"])
        self.assertEqual(result.target_options, ["price", "city"])
        self.assertEqual(result.preview[0], {"price": 100, "city": "Paris"})

    def test_valid_xlsx_reads_first_sheet_name(self) -> None:
        buffer = BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            pd.DataFrame(
                {
                    "age": [30, 45],
                    "churned": [False, True],
                }
            ).to_excel(writer, index=False, sheet_name="Customers")
            pd.DataFrame({"ignored": [1]}).to_excel(
                writer,
                index=False,
                sheet_name="Second",
            )

        result = DatasetAnalyzer().analyze("customers.xlsx", buffer.getvalue())

        self.assertEqual(result.file_type, "xlsx")
        self.assertEqual(result.sheet_name, "Customers")
        self.assertEqual(result.row_count, 2)
        self.assertEqual(result.target_options, ["age", "churned"])

    def test_unsupported_extension_is_rejected(self) -> None:
        with self.assertRaises(UnsupportedDatasetFileTypeError):
            DatasetAnalyzer().analyze("sales.json", b'{"price": 100}')

    def test_empty_file_is_rejected(self) -> None:
        with self.assertRaises(DatasetAnalyzeError):
            DatasetAnalyzer().analyze("sales.csv", b"")

    def test_unparsable_file_is_rejected(self) -> None:
        with self.assertRaises(DatasetAnalyzeError):
            DatasetAnalyzer().analyze("sales.xlsx", b"not an xlsx file")

    def test_missing_values_are_profiled_and_previewed_as_null(self) -> None:
        content = b"price,city\n100,Paris\n,London\n"

        result = DatasetAnalyzer().analyze("sales.csv", content)
        price = next(column for column in result.columns if column.name == "price")

        self.assertTrue(price.nullable)
        self.assertEqual(price.missing_count, 1)
        self.assertIsNone(result.preview[1]["price"])


class DatasetAnalyzeRouteTestCase(unittest.TestCase):
    def test_analyze_route_requires_current_user_dependency(self) -> None:
        analyze_route = next(
            route
            for route in router.routes
            if isinstance(route, APIRoute) and route.path == "/datasets/analyze"
        )

        dependencies = [dependency.call for dependency in analyze_route.dependant.dependencies]

        self.assertIn(get_current_user, dependencies)

    def test_analyze_route_rejects_files_over_upload_limit(self) -> None:
        upload = FakeUploadFile("large.csv", b"x" * (MAX_DATASET_UPLOAD_BYTES + 1))

        with self.assertRaises(HTTPException) as raised:
            asyncio.run(analyze_dataset(object(), upload))

        self.assertEqual(raised.exception.status_code, 413)


if __name__ == "__main__":
    unittest.main()
