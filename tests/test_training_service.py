import unittest
from contextlib import contextmanager
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.routing import APIRoute
from sklearn.base import BaseEstimator, RegressorMixin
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
from app.services.billing import (
    BillingService,
    InsufficientBalanceError,
    RelatedEntity,
    calculate_batch_inference_price,
    calculate_feasibility_probe_price,
    calculate_model_export_price,
    calculate_single_inference_price,
    calculate_training_price,
)
from app.services.datasets import DatasetPersistenceService
from app.services.inference import InferenceError, InferenceService
from app.services.model_artifacts import ModelArtifactService
from app.services.model_training import TrainingRunResult
from app.services.model_training import ModelTrainingError, ModelTrainingRunner
from app.services.storage import ObjectStorageService
from app.services.training import TrainingService
from app.workers.tasks import train_model


class FakeRegressor(BaseEstimator, RegressorMixin):
    def fit(self, features, target):
        self.fitted_ = True
        return self

    def predict(self, features):
        return [44 for _ in range(features.shape[0])]


def learnable_classification_csv(row_count: int = 80) -> bytes:
    rows = ["feature_a,feature_b,target"]
    split = row_count // 2
    for index in range(1, row_count + 1):
        target = "yes" if index > split else "no"
        rows.append(f"{index},{index * 10},{target}")
    return ("\n".join(rows) + "\n").encode()


def unlearnable_classification_csv(row_count: int = 80) -> bytes:
    rows = ["feature_a,feature_b,target"]
    for index in range(1, row_count + 1):
        target = "yes" if index % 2 else "no"
        rows.append(f"1,1,{target}")
    return ("\n".join(rows) + "\n").encode()


def multiclass_classification_csv(class_count: int = 30, rows_per_class: int = 10) -> bytes:
    rows = ["feature_a,feature_b,target"]
    for class_index in range(class_count):
        for row_index in range(rows_per_class):
            feature = class_index * 100 + row_index
            rows.append(f"{feature},{feature * 2},class_{class_index}")
    return ("\n".join(rows) + "\n").encode()


def numeric_high_cardinality_target_csv(row_count: int = 80) -> bytes:
    rows = ["feature_a,feature_b,target"]
    for index in range(1, row_count + 1):
        rows.append(f"{index},{index * 2},{index * 10}")
    return ("\n".join(rows) + "\n").encode()


def almost_unique_classification_target_csv(row_count: int = 80) -> bytes:
    rows = ["feature_a,feature_b,target"]
    for index in range(1, row_count + 1):
        target = f"label_{index}" if index <= 70 else "shared_label"
        rows.append(f"{index},{index * 2},{target}")
    return ("\n".join(rows) + "\n").encode()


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
            content or learnable_classification_csv(),
        )

    def test_dataset_persistence_stores_metadata_and_object(self) -> None:
        dataset = self._create_dataset()

        self.assertEqual(dataset.user_id, self.user.id)
        self.assertEqual(dataset.file_type, "csv")
        self.assertEqual(dataset.row_count, 80)
        self.assertEqual(dataset.target_options, ["feature_a", "feature_b", "target"])
        self.assertIn(dataset.object_key, self.storage.objects)

    @patch("app.workers.tasks.train_model.delay", return_value=FakeTask())
    def test_training_service_creates_job_and_sets_task_id(self, _delay) -> None:
        dataset = self._create_dataset()

        job = TrainingService(self.db, storage=self.storage).enqueue_training_job(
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

        expected_training_price = calculate_training_price(
            task_type="classification",
            model_type="logreg",
            row_count=dataset.row_count,
            column_count=dataset.column_count,
        )
        feasibility_charges = [
            entry
            for entry in ledger
            if entry.operation_type == "feasibility_probe_charge"
        ]

        self.assertEqual(
            wallet.balance,
            settings.signup_bonus_credits
            - expected_training_price
            - calculate_feasibility_probe_price(),
        )
        self.assertEqual(len(feasibility_charges), 1)
        self.assertEqual(
            feasibility_charges[0].amount,
            calculate_feasibility_probe_price(),
        )
        self.assertEqual(len(training_charges), 1)
        self.assertEqual(training_charges[0].amount, expected_training_price)
        self.assertEqual(training_charges[0].related_entity_id, str(job.id))

    def test_feasibility_probe_charges_minimum_and_returns_report(self) -> None:
        dataset = self._create_dataset()

        report = TrainingService(self.db, storage=self.storage).run_feasibility_probe(
            user_id=self.user.id,
            dataset_id=dataset.id,
            target_column="target",
            task_type="classification",
            model_types=["logreg"],
            random_state=42,
        )

        self.assertTrue(report.feasible)
        self.assertEqual(report.small_sample_size, 20)
        self.assertEqual(report.large_sample_size, 50)
        self.assertEqual(report.models[0].model_type, "logreg")

        ledger = BillingService(self.db).list_ledger(self.user.id)
        feasibility_charges = [
            entry
            for entry in ledger
            if entry.operation_type == "feasibility_probe_charge"
        ]
        self.assertEqual(len(feasibility_charges), 1)
        self.assertEqual(
            feasibility_charges[0].amount,
            calculate_feasibility_probe_price(),
        )

    def test_feasibility_probe_uses_adaptive_sample_sizes_for_multiclass(
        self,
    ) -> None:
        dataset = self._create_dataset(multiclass_classification_csv())

        report = TrainingService(self.db, storage=self.storage).run_feasibility_probe(
            user_id=self.user.id,
            dataset_id=dataset.id,
            target_column="target",
            task_type="classification",
            model_types=["randomforest"],
            random_state=42,
        )

        self.assertEqual(report.small_sample_size, 60)
        self.assertEqual(report.large_sample_size, 150)
        self.assertEqual(report.models[0].model_type, "randomforest")

    def test_feasibility_probe_recommends_regression_for_numeric_high_cardinality_target(
        self,
    ) -> None:
        dataset = self._create_dataset(numeric_high_cardinality_target_csv())

        with self.assertRaises(ValueError) as raised:
            TrainingService(self.db, storage=self.storage).run_feasibility_probe(
                user_id=self.user.id,
                dataset_id=dataset.id,
                target_column="target",
                task_type="classification",
                model_types=["logreg"],
                random_state=42,
            )

        self.assertIn("Choose regression", str(raised.exception))

    def test_feasibility_probe_rejects_almost_unique_classification_target(
        self,
    ) -> None:
        dataset = self._create_dataset(almost_unique_classification_target_csv())

        with self.assertRaises(ValueError) as raised:
            TrainingService(self.db, storage=self.storage).run_feasibility_probe(
                user_id=self.user.id,
                dataset_id=dataset.id,
                target_column="target",
                task_type="classification",
                model_types=["logreg"],
                random_state=42,
            )

        self.assertIn("almost unique", str(raised.exception))

    def test_feasibility_probe_reports_not_enough_rows_for_many_classes(
        self,
    ) -> None:
        dataset = self._create_dataset(
            multiclass_classification_csv(class_count=30, rows_per_class=6)
        )

        with self.assertRaises(ValueError) as raised:
            TrainingService(self.db, storage=self.storage).run_feasibility_probe(
                user_id=self.user.id,
                dataset_id=dataset.id,
                target_column="target",
                task_type="classification",
                model_types=["randomforest"],
                random_state=42,
            )

        self.assertIn("not contain enough rows", str(raised.exception))

    @patch("app.workers.tasks.train_model.delay")
    def test_training_service_rejects_unlearnable_dataset_without_full_charge(
        self,
        delay,
    ) -> None:
        dataset = self._create_dataset(unlearnable_classification_csv())

        with self.assertRaises(ValueError):
            TrainingService(self.db, storage=self.storage).enqueue_training_job(
                user_id=self.user.id,
                dataset_id=dataset.id,
                target_column="target",
                test_size=0.25,
                random_state=42,
                task_type="classification",
                model_type="logreg",
            )

        ledger = BillingService(self.db).list_ledger(self.user.id)
        self.assertEqual(
            len(
                [
                    entry
                    for entry in ledger
                    if entry.operation_type == "feasibility_probe_charge"
                ]
            ),
            1,
        )
        self.assertEqual(
            len(
                [
                    entry for entry in ledger if entry.operation_type == "training_charge"
                ]
            ),
            0,
        )
        self.assertEqual(self.db.query(TrainingJob).count(), 0)
        delay.assert_not_called()

    def test_training_service_rejects_dataset_owned_by_another_user(self) -> None:
        dataset = self._create_dataset()
        self.db.commit()
        AuthService(self.db).register(email="other@example.com", password="password123")
        other = self.db.query(User).filter_by(email="other@example.com").one()

        with self.assertRaises(ValueError):
            TrainingService(self.db, storage=self.storage).enqueue_training_job(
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
        self.storage.objects["datasets/large.csv"] = learnable_classification_csv()

        with self.assertRaises(InsufficientBalanceError):
            TrainingService(self.db, storage=self.storage).enqueue_training_job(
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

    @patch("app.services.storage.ObjectStorageService.get_bytes")
    @patch("app.workers.tasks.train_model.delay", return_value=FakeTask())
    def test_training_route_enqueues_expected_model(self, _delay, get_bytes) -> None:
        get_bytes.return_value = learnable_classification_csv()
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

    def test_training_runner_can_serialize_pipeline_artifact(self) -> None:
        dataset = self._create_dataset(
            b"feature_a,feature_b,target\n"
            b"1,10,no\n2,20,yes\n3,30,no\n4,40,yes\n5,50,no\n6,60,yes\n"
        )
        job = self._create_job(dataset.id, "classification", "randomforest")

        result = ModelTrainingRunner(
            self.db,
            storage=self.storage,
        ).train_with_artifact(job, dataset)
        artifact = ModelArtifactService(
            self.db,
            storage=self.storage,
        ).save_pipeline_artifact(
            job=job,
            content=result.artifact_bytes,
            checksum_sha256=result.artifact_checksum_sha256,
        )

        self.assertEqual(artifact.training_job_id, job.id)
        self.assertEqual(artifact.artifact_type, "pipeline_joblib")
        self.assertEqual(artifact.status, "active")
        self.assertEqual(artifact.size_bytes, len(result.artifact_bytes))
        self.assertIn(artifact.object_key, self.storage.objects)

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
        catboost_cls.return_value = FakeRegressor()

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

    def test_failed_training_refunds_training_charge(self) -> None:
        dataset = DatasetRepository(self.db).create(
            user_id=self.user.id,
            filename="bad.csv",
            file_type="csv",
            sheet_name=None,
            object_key="datasets/bad.csv",
            row_count=100,
            column_count=10,
            columns=[],
            target_options=["target"],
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
        related_entity = RelatedEntity(
            entity_type="training_job",
            entity_id=str(job.id),
        )
        training_price = calculate_training_price(
            task_type=job.task_type,
            model_type=job.model_type,
            row_count=dataset.row_count,
            column_count=dataset.column_count,
        )
        billing = BillingService(self.db)
        billing.charge(
            self.user.id,
            training_price,
            "training_charge",
            related_entity,
        )

        @contextmanager
        def session_context():
            yield self.db

        with (
            patch("app.workers.tasks.SessionLocal", session_context),
            patch(
                "app.services.model_training.ModelTrainingRunner.train_with_artifact",
                side_effect=ModelTrainingError("Dataset file could not be parsed"),
            ),
        ):
            with self.assertRaises(ModelTrainingError):
                train_model.run(job.id)

        reloaded = TrainingJobRepository(self.db).get_by_id(job.id)
        wallet = billing.get_or_create_wallet(self.user.id)
        ledger = billing.list_ledger(self.user.id)
        refunds = [
            entry for entry in ledger if entry.operation_type == "training_refund"
        ]

        self.assertIsNotNone(reloaded)
        self.assertEqual(reloaded.status, "failed")
        self.assertEqual(reloaded.error, "Dataset file could not be parsed")
        self.assertEqual(wallet.balance, settings.signup_bonus_credits)
        self.assertEqual(len(refunds), 1)
        self.assertEqual(refunds[0].amount, training_price)
        self.assertEqual(refunds[0].related_entity_id, str(job.id))

    def test_artifact_save_failure_marks_job_failed_and_refunds_training_charge(
        self,
    ) -> None:
        dataset = DatasetRepository(self.db).create(
            user_id=self.user.id,
            filename="training.csv",
            file_type="csv",
            sheet_name=None,
            object_key="datasets/training.csv",
            row_count=100,
            column_count=10,
            columns=[],
            target_options=["target"],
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
        related_entity = RelatedEntity(
            entity_type="training_job",
            entity_id=str(job.id),
        )
        training_price = calculate_training_price(
            task_type=job.task_type,
            model_type=job.model_type,
            row_count=dataset.row_count,
            column_count=dataset.column_count,
        )
        billing = BillingService(self.db)
        billing.charge(
            self.user.id,
            training_price,
            "training_charge",
            related_entity,
        )

        @contextmanager
        def session_context():
            yield self.db

        training_result = TrainingRunResult(
            metrics={"r2": 1.0},
            artifact_bytes=b"model",
            artifact_size_bytes=5,
            artifact_checksum_sha256="0" * 64,
        )
        with (
            patch("app.workers.tasks.SessionLocal", session_context),
            patch(
                "app.services.model_training.ModelTrainingRunner.train_with_artifact",
                return_value=training_result,
            ),
            patch(
                "app.services.model_artifacts.ModelArtifactService.save_pipeline_artifact",
                side_effect=RuntimeError("artifact write failed"),
            ),
        ):
            with self.assertRaises(RuntimeError):
                train_model.run(job.id)

        reloaded = TrainingJobRepository(self.db).get_by_id(job.id)
        wallet = billing.get_or_create_wallet(self.user.id)
        refunds = [
            entry
            for entry in billing.list_ledger(self.user.id)
            if entry.operation_type == "training_refund"
        ]
        self.assertIsNotNone(reloaded)
        self.assertEqual(reloaded.status, "failed")
        self.assertEqual(reloaded.error, "artifact write failed")
        self.assertEqual(wallet.balance, settings.signup_bonus_credits)
        self.assertEqual(len(refunds), 1)


class InferenceServiceTestCase(unittest.TestCase):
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

    def _create_completed_job(self):
        dataset = DatasetPersistenceService(
            self.db,
            storage=self.storage,
        ).create_dataset(self.user.id, "training.csv", learnable_classification_csv())
        job = TrainingJobRepository(self.db).create(
            user_id=self.user.id,
            dataset_id=dataset.id,
            task_type="classification",
            model_type="logreg",
            target_column="target",
            test_size=0.25,
            random_state=42,
        )
        result = ModelTrainingRunner(
            self.db,
            storage=self.storage,
        ).train_with_artifact(job, dataset)
        ModelArtifactService(self.db, storage=self.storage).save_pipeline_artifact(
            job=job,
            content=result.artifact_bytes,
            checksum_sha256=result.artifact_checksum_sha256,
        )
        TrainingJobRepository(self.db).mark_completed(job, result.metrics)
        return dataset, job

    def _service(self) -> InferenceService:
        return InferenceService(
            self.db,
            artifact_service=ModelArtifactService(self.db, storage=self.storage),
        )

    def test_single_inference_charges_once_per_idempotency_key(self) -> None:
        _dataset, job = self._create_completed_job()

        first = self._service().predict_single(
            user_id=self.user.id,
            job_id=job.id,
            features={"feature_a": 70, "feature_b": 700},
            idempotency_key="single-1",
        )
        second = self._service().predict_single(
            user_id=self.user.id,
            job_id=job.id,
            features={"feature_a": 70, "feature_b": 700},
            idempotency_key="single-1",
        )

        wallet = BillingService(self.db).get_or_create_wallet(self.user.id)
        ledger = BillingService(self.db).list_ledger(self.user.id)
        charges = [
            entry for entry in ledger if entry.operation_type == "inference_charge"
        ]
        self.assertEqual(first.price, calculate_single_inference_price())
        self.assertEqual(second.result.prediction, first.result.prediction)
        self.assertIsNotNone(first.result.probabilities)
        self.assertEqual(len(charges), 1)
        self.assertEqual(
            wallet.balance,
            settings.signup_bonus_credits - calculate_single_inference_price(),
        )

    def test_batch_inference_returns_predictions_and_charges_by_row_count(self) -> None:
        _dataset, job = self._create_completed_job()

        result = self._service().predict_batch(
            user_id=self.user.id,
            job_id=job.id,
            filename="batch.csv",
            content=b"feature_a,feature_b\n70,700\n10,100\n",
            idempotency_key="batch-1",
        )

        self.assertEqual(result.row_count, 2)
        self.assertEqual(result.price, calculate_batch_inference_price(2))
        self.assertEqual(len(result.rows), 2)
        self.assertIn("prediction", result.rows[0])

    def test_model_export_charges_once_per_job(self) -> None:
        _dataset, job = self._create_completed_job()

        first = self._service().export_model(user_id=self.user.id, job_id=job.id)
        second = self._service().export_model(user_id=self.user.id, job_id=job.id)

        wallet = BillingService(self.db).get_or_create_wallet(self.user.id)
        ledger = BillingService(self.db).list_ledger(self.user.id)
        charges = [
            entry for entry in ledger if entry.operation_type == "model_export_charge"
        ]
        self.assertEqual(first.content, second.content)
        self.assertEqual(first.price, calculate_model_export_price())
        self.assertEqual(len(charges), 1)
        self.assertEqual(
            wallet.balance,
            settings.signup_bonus_credits - calculate_model_export_price(),
        )

    def test_invalid_feature_schema_is_rejected_without_charge(self) -> None:
        _dataset, job = self._create_completed_job()

        with self.assertRaises(InferenceError):
            self._service().predict_single(
                user_id=self.user.id,
                job_id=job.id,
                features={"feature_a": 70},
                idempotency_key="bad-1",
            )

        ledger = BillingService(self.db).list_ledger(self.user.id)
        self.assertEqual(
            len([entry for entry in ledger if entry.operation_type == "inference_charge"]),
            0,
        )


if __name__ == "__main__":
    unittest.main()
