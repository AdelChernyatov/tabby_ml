import unittest

from app.workers.tasks import fake_train, ping


class TrainingTasksTestCase(unittest.TestCase):
    def test_ping_task_returns_ok_status(self) -> None:
        self.assertEqual(ping.run(), {"status": "ok"})

    def test_fake_training_task_returns_metrics_payload(self) -> None:
        result = fake_train.run("dataset-1", "price")

        self.assertEqual(result["dataset_id"], "dataset-1")
        self.assertEqual(result["target_column"], "price")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["model_type"], "fake-baseline")
        self.assertEqual(result["accuracy_percent"], 91)


if __name__ == "__main__":
    unittest.main()
