import json
import unittest
from unittest.mock import Mock

from app.frontend.api_client import (
    TabbyApiClient,
    TabbyApiError,
    UploadedDatasetFile,
    training_endpoint,
)


class FakeResponse:
    def __init__(
        self,
        status_code: int,
        payload=None,
        text: str = "",
        reason: str = "",
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self.payload = payload
        self.text = text
        self.reason = reason
        self.content = (
            content
            if content is not None
            else json.dumps(payload).encode() if payload is not None else b""
        )
        self.headers = headers or {}

    def json(self):
        if self.payload is None:
            raise ValueError("No JSON")
        return self.payload


class FrontendApiClientTestCase(unittest.TestCase):
    def test_bearer_token_is_sent_for_authenticated_requests(self) -> None:
        session = Mock()
        session.request.return_value = FakeResponse(200, {"id": 1})
        client = TabbyApiClient(
            base_url="http://api.test",
            token="token-1",
            session=session,
        )

        self.assertEqual(client.me(), {"id": 1})

        session.request.assert_called_once()
        self.assertEqual(
            session.request.call_args.kwargs["headers"]["Authorization"],
            "Bearer token-1",
        )

    def test_training_endpoint_maps_task_and_model(self) -> None:
        self.assertEqual(
            training_endpoint("classification", "logreg"),
            "/training/classification/logreg",
        )
        self.assertEqual(
            training_endpoint("regression", "randomforest"),
            "/training/regression/randomforest",
        )

    def test_enqueue_training_uses_selected_endpoint_and_defaults(self) -> None:
        session = Mock()
        session.request.return_value = FakeResponse(200, {"job_id": 7})
        client = TabbyApiClient(
            base_url="http://api.test",
            token="token-1",
            session=session,
        )

        client.enqueue_training(
            task_type="regression",
            model_type="catboost",
            dataset_id=3,
            target_column="price",
        )

        args = session.request.call_args.args
        kwargs = session.request.call_args.kwargs
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "http://api.test/training/regression/catboost")
        self.assertEqual(
            kwargs["json"],
            {
                "dataset_id": 3,
                "target_column": "price",
                "test_size": 0.2,
                "random_state": 42,
            },
        )

    def test_training_feasibility_posts_selected_model_probe(self) -> None:
        session = Mock()
        session.request.return_value = FakeResponse(200, {"feasible": True})
        client = TabbyApiClient(
            base_url="http://api.test",
            token="token-1",
            session=session,
        )

        client.training_feasibility(
            task_type="classification",
            model_type="logreg",
            dataset_id=3,
            target_column="churn",
        )

        args = session.request.call_args.args
        kwargs = session.request.call_args.kwargs
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "http://api.test/training/feasibility")
        self.assertEqual(
            kwargs["json"],
            {
                "dataset_id": 3,
                "target_column": "churn",
                "task_type": "classification",
                "model_types": ["logreg"],
                "random_state": 42,
            },
        )

    def test_predict_single_posts_features_and_idempotency_key(self) -> None:
        session = Mock()
        session.request.return_value = FakeResponse(200, {"result": {"prediction": 1}})
        client = TabbyApiClient(
            base_url="http://api.test",
            token="token-1",
            session=session,
        )

        client.predict_single(
            job_id=7,
            features={"feature_a": 1},
            idempotency_key="idem-1",
        )

        args = session.request.call_args.args
        kwargs = session.request.call_args.kwargs
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "http://api.test/inference/jobs/7/predict")
        self.assertEqual(
            kwargs["json"],
            {
                "idempotency_key": "idem-1",
                "features": {"feature_a": 1},
            },
        )

    def test_predict_batch_posts_file_and_idempotency_key(self) -> None:
        session = Mock()
        session.request.return_value = FakeResponse(200, {"predictions": []})
        client = TabbyApiClient(
            base_url="http://api.test",
            token="token-1",
            session=session,
        )

        client.predict_batch(
            job_id=7,
            dataset_file=UploadedDatasetFile("batch.csv", b"a\n1\n", "text/csv"),
            idempotency_key="idem-1",
        )

        args = session.request.call_args.args
        kwargs = session.request.call_args.kwargs
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "http://api.test/inference/jobs/7/batch")
        self.assertEqual(kwargs["data"], {"idempotency_key": "idem-1"})
        self.assertEqual(kwargs["files"]["file"][0], "batch.csv")

    def test_download_model_returns_binary_file(self) -> None:
        session = Mock()
        session.request.return_value = FakeResponse(
            200,
            content=b"model-bytes",
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Disposition": 'attachment; filename="model.joblib"',
            },
        )
        client = TabbyApiClient(
            base_url="http://api.test",
            token="token-1",
            session=session,
        )

        downloaded = client.download_model(7)

        self.assertEqual(downloaded.filename, "model.joblib")
        self.assertEqual(downloaded.content, b"model-bytes")
        self.assertEqual(downloaded.content_type, "application/octet-stream")

    def test_http_error_becomes_readable_client_error(self) -> None:
        session = Mock()
        session.request.return_value = FakeResponse(
            400,
            {"detail": "Only numeric feature columns are supported"},
        )
        client = TabbyApiClient(
            base_url="http://api.test",
            token="token-1",
            session=session,
        )

        with self.assertRaises(TabbyApiError) as raised:
            client.training_job(7)

        self.assertIn("API error 400", str(raised.exception))
        self.assertIn("Only numeric feature columns", str(raised.exception))

    def test_unsupported_training_model_is_rejected(self) -> None:
        with self.assertRaises(TabbyApiError):
            training_endpoint("classification", "linreg")


if __name__ == "__main__":
    unittest.main()
