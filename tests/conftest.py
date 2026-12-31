import logging
import pytest
import os
import sys

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ.setdefault("TABLE_NAME", "test")
os.environ.setdefault("SENDER_EMAIL", "sender@example.com")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))

# Lambda's JSON formatter silently drops an `extra` field named like one of its own
LAMBDA_KEYS = {"timestamp", "level", "message", "logger", "stackTrace", "errorType",
               "errorMessage", "requestId", "location"}


@pytest.fixture(autouse=True)
def no_log_field_is_lost(caplog):
    yield
    blank = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}
    for record in caplog.get_records("call"):
        lost = (set(record.__dict__) - blank) & LAMBDA_KEYS
        assert not lost, f"Lambda would drop {lost} from '{record.getMessage()}'"
