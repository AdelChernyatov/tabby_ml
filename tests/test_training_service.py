import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.routing import APIRoute
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import models  # noqa: F401
from app.api.deps import get_current_user
from app.api.v1 import training as training_routes
from app.core.config import settings
from app.db.base import Base
from app.models.training_job import TrainingJob
from app.models.user import User
from app.repositories.datasets import DatasetRepository
from app.repositories.training_jobs import TrainingJobRepository
from app.schemas.training import TrainingRequest
from app.services.auth import AuthService
from app.services.billing import BillingService, InsufficientBalanceError
from app.services.datasets import DatasetPersistenceService
from app.services.model_training import ModelTrainingError, ModelTrainingRunner
from app.services.storage import ObjectStorageService
from app.services.training import TrainingService


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_bytes(
        self,
        object_key: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> None:
        del content_type
        self.objects[object_key] = content

    def get_bytes(self, object_key: str) -> bytes:
        return self.objects[object_key]


class FakeObjectResponse:
    def __init__(self, content: bytes) -> None:
        self.content = content
        self.closed = False
        self.released = False

    def read(self) -> bytes:
        return self.content

    def close(self) -> None:
        self.closed = True

    def release_conn(self) -> None:
        self.released = True


class FakeMinioClient:
    def __init__(self) -> None:
        self.put_calls: list[tuple] = []
        self.response = FakeObjectResponse(b"stored")

    def put_object(self, *args, **kwargs) -> None:
        self.put_calls.append((args, kwargs))

    def get_object(self, *_args, **_kwargs) -> FakeObjectResponse:
        return self.response


class FakeTask:
    id = "task-1"


class TrainingServiceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        self.db = self.SessionLocal()
        AuthService(self.db).register(email="user@example.com", password="password123")
        self.user = self.db.query(User).filter_by(email="user@example.com").one()
        self.storage = FakeStorage()

    def tearDown(self) -> None:
        self.db.close()

    def _create_dataset(self, content: bytes | None = None):
        return DatasetPersistenceService(
            self.db,
            storage=self.storage,
        ).create_dataset(
            self.user.id,
            "training.csv",
            content
            or b"feature_a,feature_b,target\n1,10,0\n2,20,1\n3,30,0\n4,40,1\n",
        )

    def test_dataset_persistence_stores_metadata_and_object(self) -> None:
        dataset = self._create_dataset()

        self.assertEqual(dataset.user_id, self.user.id)
        self.assertEqual(dataset.file_type, "csv")
        self.assertEqual(dataset.row_count, 4)
        self.assertEqual(dataset.target_options, ["feature_a", "feature_b", "target"])
        self.assertIn(dataset.object_key, self.storage.objects)

    @patch("app.workers.tasks.train_model.delay", return_value=FakeTask())
    def test_training_service_creates_job_and_sets_task_id(self, _delay) -> None:
        dataset = self._create_dataset()

        job = TrainingService(self.db).enqueue_training_job(
            user_id=self.user.id,
            dataset_id=dataset.id,
            target_column="target",
            test_size=0.25,
            random_state=42,
            task_type="classification",
            model_type="logreg",
        )

        self.assertEqual(job.dataset_id, dataset.id)
        self.assertEqual(job.task_id, "task-1")
        self.assertEqual(job.status, "queued")
        self.assertEqual(job.task_type, "classification")
        self.assertEqual(job.model_type, "logreg")

        wallet = BillingService(self.db).get_or_create_wallet(self.user.id)
        ledger = BillingService(self.db).list_ledger(self.user.id)
        training_charges = [
            entry for entry in ledger if entry.operation_type == "training_charge"
        ]

        self.assertEqual(wallet.balance, settings.signup_bonus_credits - 1)
        self.assertEqual(len(training_charges), 1)
        self.assertEqual(training_charges[0].amount, 1)
        self.assertEqual(training_charges[0].related_entity_id, str(job.id))

    def test_training_service_rejects_dataset_owned_by_another_user(self) -> None:
        dataset = self._create_dataset()
        self.db.commit()
        AuthService(self.db).register(email="other@example.com", password="password123")
        other = self.db.query(User).filter_by(email="other@example.com").one()

        with self.assertRaises(ValueError):
            TrainingService(self.db).enqueue_training_job(
                user_id=other.id,
                dataset_id=dataset.id,
                target_column="target",
                test_size=0.2,
                random_state=42,
                task_type="classification",
                model_type="logreg",
            )

    @patch("app.workers.tasks.train_model.delay")
    def test_training_service_rejects_insufficient_balance_without_job(
        self,
        delay,
    ) -> None:
        dataset = DatasetRepository(self.db).create(
            user_id=self.user.id,
            filename="large.csv",
            file_type="csv",
            sheet_name=None,
            object_key="datasets/large.csv",
            row_count=2000,
            column_count=10,
            columns=[],
            target_options=["target"],
            preview=[],
        )

        with self.assertRaises(InsufficientBalanceError):
            TrainingService(self.db).enqueue_training_job(
                user_id=self.user.id,
                dataset_id=dataset.id,
                target_column="target",
                test_size=0.2,
                random_state=42,
                task_type="classification",
                model_type="catboost",
            )

        self.assertEqual(self.db.query(TrainingJob).count(), 0)
        delay.assert_not_called()

    def test_all_model_specific_routes_require_auth_dependency(self) -> None:
        expected_paths = {
            "/training/regression/linreg",
            "/training/regression/randomforest",
            "/training/regression/catboost",
            "/training/classification/logreg",
            "/training/classification/randomforest",
            "/training/classification/catboost",
        }
        routes = [
            route
            for route in training_routes.router.routes
            if isinstance(route, APIRoute) and route.path in expected_paths
        ]

        self.assertEqual({route.path for route in routes}, expected_paths)
        for route in routes:
            dependencies = [
                dependency.call for dependency in route.dependant.dependencies
            ]
            self.assertIn(get_current_user, dependencies)

    @patch("app.workers.tasks.train_model.delay", return_value=FakeTask())
    def test_training_route_enqueues_expected_model(self, _delay) -> None:
        dataset = self._create_dataset()

        response = training_routes.enqueue_logistic_regression(
            TrainingRequest(dataset_id=dataset.id, target_column="target"),
            self.user,
            self.db,
        )

        self.assertEqual(response.task_id, "task-1")
        self.assertEqual(response.task_type, "classification")
        self.assertEqual(response.model_type, "logreg")

    def test_training_route_returns_not_found_for_unowned_dataset(self) -> None:
        with self.assertRaises(HTTPException) as raised:
            training_routes.enqueue_linear_regression(
                TrainingRequest(dataset_id=999, target_column="target"),
                self.user,
                self.db,
            )

        self.assertEqual(raised.exception.status_code, 404)


class ObjectStorageServiceTestCase(unittest.TestCase):
    def test_put_and_get_bytes_use_configured_bucket(self) -> None:
        client = FakeMinioClient()
        storage = ObjectStorageService(client=client, bucket_name="test-bucket")

        storage.put_bytes("datasets/file.csv", b"stored", content_type="text/csv")
        content = storage.get_bytes("datasets/file.csv")

        self.assertEqual(content, b"stored")
        self.assertEqual(client.put_calls[0][0][0], "test-bucket")
        self.assertEqual(client.put_calls[0][0][1], "datasets/file.csv")
        self.assertTrue(client.response.closed)
        self.assertTrue(client.response.released)


class ModelTrainingRunnerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        self.db = self.SessionLocal()
        AuthService(self.db).register(email="user@example.com", password="password123")
        self.user = self.db.query(User).filter_by(email="user@example.com").one()
        self.storage = FakeStorage()

    def tearDown(self) -> None:
        self.db.close()

    def _create_dataset(self, content: bytes):
        return DatasetPersistenceService(
            self.db,
            storage=self.storage,
        ).create_dataset(self.user.id, "training.csv", content)

    def _create_job(self, dataset_id: int, task_type: str, model_type: str):
        return TrainingJobRepository(self.db).create(
            user_id=self.user.id,
            dataset_id=dataset_id,
            task_type=task_type,
            model_type=model_type,
            target_column="target",
            test_size=0.25,
            random_state=42,
        )

    def test_linear_regression_training_returns_standard_metrics(self) -> None:
        dataset = self._create_dataset(
            b"feature_a,feature_b,target\n"
            b"1,10,11\n2,20,22\n3,30,33\n4,40,44\n5,50,55\n6,60,66\n"
        )
        job = self._create_job(dataset.id, "regression", "linreg")

        metrics = ModelTrainingRunner(self.db, storage=self.storage).train(job, dataset)

        self.assertEqual(set(metrics), {"mae", "rmse", "r2"})

    def test_random_forest_classifier_training_returns_standard_metrics(self) -> None:
        dataset = self._create_dataset(
            b"feature_a,feature_b,target\n"
            b"1,10,no\n2,20,yes\n3,30,no\n4,40,yes\n5,50,no\n6,60,yes\n"
        )
        job = self._create_job(dataset.id, "classification", "randomforest")

        metrics = ModelTrainingRunner(self.db, storage=self.storage).train(job, dataset)

        self.assertEqual(
            set(metrics),
            {"accuracy", "precision_macro", "recall_macro", "f1_macro"},
        )

    def test_categorical_feature_column_is_tfidf_encoded_for_training(self) -> None:
        dataset = self._create_dataset(
            b"feature_a,city,target\n"
            b"1,A,10\n2,B,20\n3,A,30\n4,B,40\n5,A,50\n6,B,60\n"
        )
        job = self._create_job(dataset.id, "regression", "linreg")

        metrics = ModelTrainingRunner(self.db, storage=self.storage).train(job, dataset)

        self.assertEqual(set(metrics), {"mae", "rmse", "r2"})

    def test_missing_target_values_are_rejected(self) -> None:
        dataset = self._create_dataset(
            b"feature_a,feature_b,target\n1,10,0\n2,20,\n3,30,1\n"
        )
        job = self._create_job(dataset.id, "classification", "logreg")

        with self.assertRaises(ModelTrainingError):
            ModelTrainingRunner(self.db, storage=self.storage).train(job, dataset)

    def test_classification_requires_at_least_two_classes(self) -> None:
        dataset = self._create_dataset(
            b"feature_a,feature_b,target\n1,10,yes\n2,20,yes\n3,30,yes\n"
        )
        job = self._create_job(dataset.id, "classification", "logreg")

        with self.assertRaises(ModelTrainingError):
            ModelTrainingRunner(self.db, storage=self.storage).train(job, dataset)

    @patch("app.services.model_training.CatBoostRegressor")
    def test_catboost_regression_path_uses_catboost_model(self, catboost_cls) -> None:
        dataset = self._create_dataset(
            b"feature_a,feature_b,target\n"
            b"1,10,11\n2,20,22\n3,30,33\n4,40,44\n5,50,55\n6,60,66\n"
        )
        job = self._create_job(dataset.id, "regression", "catboost")
        catboost_cls.return_value.predict.return_value = [44, 55]

        metrics = ModelTrainingRunner(self.db, storage=self.storage).train(job, dataset)

        self.assertEqual(set(metrics), {"mae", "rmse", "r2"})
        catboost_cls.assert_called_once()


class WorkerTaskStatusTestCase(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        self.db = self.SessionLocal()
        AuthService(self.db).register(email="user@example.com", password="password123")
        self.user = self.db.query(User).filter_by(email="user@example.com").one()

    def tearDown(self) -> None:
        self.db.close()

    def test_failed_training_status_is_persisted(self) -> None:
        dataset = DatasetRepository(self.db).create(
            user_id=self.user.id,
            filename="bad.csv",
            file_type="csv",
            sheet_name=None,
            object_key="datasets/bad.csv",
            row_count=1,
            column_count=1,
            columns=[],
            target_options=[],
            preview=[],
        )
        job = TrainingJobRepository(self.db).create(
            user_id=self.user.id,
            dataset_id=dataset.id,
            task_type="regression",
            model_type="linreg",
            target_column="target",
            test_size=0.2,
            random_state=42,
        )

        TrainingJobRepository(self.db).mark_failed(job, "Dataset file could not be parsed")

        reloaded = TrainingJobRepository(self.db).get_by_id(job.id)
        self.assertIsNotNone(reloaded)
        self.assertEqual(reloaded.status, "failed")
        self.assertEqual(reloaded.error, "Dataset file could not be parsed")


if __name__ == "__main__":
    unittest.main()
