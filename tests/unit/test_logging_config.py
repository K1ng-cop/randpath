import json
import logging

from ingestion.logging_config import JsonFormatter


def test_json_formatter_writes_one_object_with_the_extra_fields():
    record = logging.LogRecord("randpath.ingestion", logging.WARNING, __file__, 1, "file_processed", None, None)
    record.batch_id = 7
    record.status = "failed"

    entry = json.loads(JsonFormatter().format(record))

    assert (entry["event"], entry["level"], entry["logger"]) == ("file_processed", "warning", "randpath.ingestion")
    assert (entry["batch_id"], entry["status"]) == (7, "failed")
    assert "ts" in entry