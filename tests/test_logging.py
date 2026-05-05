import json
import logging
import unittest

from app.core.logging import JsonFormatter, reset_request_id, set_request_id


class LoggingTestCase(unittest.TestCase):
    def test_json_formatter_emits_structured_log_line(self) -> None:
        record = logging.LogRecord(
            name="app.tests",
            level=logging.INFO,
            pathname=__file__,
            lineno=10,
            msg="billing event",
            args=(),
            exc_info=None,
        )
        record.user_id = 123
        record.amount = 50

        payload = json.loads(JsonFormatter().format(record))

        self.assertEqual(payload["level"], "INFO")
        self.assertEqual(payload["logger"], "app.tests")
        self.assertEqual(payload["message"], "billing event")
        self.assertEqual(payload["user_id"], 123)
        self.assertEqual(payload["amount"], 50)
        self.assertIn("timestamp", payload)

    def test_json_formatter_includes_context_request_id(self) -> None:
        token = set_request_id("request-1")
        try:
            record = logging.LogRecord(
                name="app.tests",
                level=logging.INFO,
                pathname=__file__,
                lineno=10,
                msg="request event",
                args=(),
                exc_info=None,
            )

            payload = json.loads(JsonFormatter().format(record))
        finally:
            reset_request_id(token)

        self.assertEqual(payload["request_id"], "request-1")


if __name__ == "__main__":
    unittest.main()
