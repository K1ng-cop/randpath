"""Track each ingestion run in ops.ingestion_run.

    with ingestion_run(conn, source="synthetic", triggered_by="cli") as run:
        for path in files:
            run.record(load_statement(conn, path, customer_id, run_id=run.run_id))

The run row is written as 'running' before any file is touched, so even a crash
that kills the process leaves a trace.
"""
from __future__ import annotations

import logging
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Iterator

import psycopg

if TYPE_CHECKING:
    from ingestion.loaders.bronze import LoadResult

log = logging.getLogger("randpath.ingestion")

FILE_LOG_LEVEL = {"loaded": logging.DEBUG, "skipped_duplicate_file": logging.DEBUG, "failed": logging.WARNING}

FINISH_RUN = """
UPDATE ops.ingestion_run SET
    status = %(status)s,
    finished_at = clock_timestamp(),
    files_seen = %(seen)s,
    files_loaded = %(loaded)s,
    files_failed = %(failed)s,
    files_skipped = %(skipped)s,
    rows_loaded = %(rows_loaded)s,
    rows_rejected = %(rows_rejected)s,
    error_message = %(error)s
WHERE run_id = %(run_id)s
"""


@dataclass
class RunTracker:
    run_id: int
    files: Counter = field(default_factory=Counter)
    rows_loaded: int = 0
    rows_rejected: int = 0

    def record(self, result: LoadResult) -> None:
        self.files[result.status] += 1
        self.rows_loaded += result.rows
        self.rows_rejected += result.rejected
        log.log(
            FILE_LOG_LEVEL.get(result.status, logging.INFO),
            "file_processed",
            extra={
                "run_id": self.run_id,
                "file": result.path.name,
                "status": result.status,
                "batch_id": result.batch_id,
                "rows": result.rows,
                "rejected": result.rejected,
                "file_rule": result.file_rule,
            },
        )

    @property
    def outcome(self) -> str:
        return "partial" if self.files["failed"] else "succeeded"
    
@contextmanager
def ingestion_run(conn: psycopg.Connection, source: str, triggered_by: str = "cli") -> Iterator[RunTracker]:
    with conn.transaction():
        run_id = conn.execute(
            "INSERT INTO ops.ingestion_run (source, triggered_by) VALUES (%s, %s) RETURNING run_id",
            (source, triggered_by),
        ).fetchone()[0]
    run = RunTracker(run_id)
    log.info("run_started", extra={"run_id": run_id, "source": source, "triggered_by": triggered_by})

    status, error = "failed", None
    try:
        yield run
        status = run.outcome
    except BaseException as exc:  # includes Ctrl+C, so an interrupted run is still marked failed
        error = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        summary = {
            "run_id": run_id,
            "status": status,
            "seen": sum(run.files.values()),
            "loaded": run.files["loaded"],
            "failed": run.files["failed"],
            "skipped": run.files["skipped_duplicate_file"],
            "rows_loaded": run.rows_loaded,
            "rows_rejected": run.rows_rejected,
            "error": error,
        }
        try:
            with conn.transaction():
                conn.execute(FINISH_RUN, summary)
        except psycopg.Error:
            log.exception("run_finish_not_recorded", extra={"run_id": run_id})
        log.log(logging.ERROR if status == "failed" else logging.INFO, "run_finished", extra=summary)
        
