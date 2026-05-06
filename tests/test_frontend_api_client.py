import json
import unittest
from unittest.mock import Mock

from app.frontend.api_client import (
    TabbyApiClient,
    TabbyApiError,
    training_endpoint,
)


class FakeResponse:
    def __init__(
        self,
        status_code: int,
        payload=None,
        text: str = "",
        reason: str = "",
    ) -> None:
        self.status_code = status_code
        self.payload = payload
        self.text = text
        self.reason = reason
        self.content = json.dumps(payload).encode() if payload is not None else b""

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
