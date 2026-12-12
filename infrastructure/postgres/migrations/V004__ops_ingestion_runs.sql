-- One row per pipeline run, written as 'running' before any file is touched.
CREATE TABLE ops.ingestion_run (
    run_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source        TEXT        NOT NULL,
    triggered_by  TEXT        NOT NULL,
    status        TEXT        NOT NULL DEFAULT 'running'
                  CHECK (status IN ('running', 'succeeded', 'partial', 'failed')),
    started_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    finished_at   TIMESTAMPTZ,
    files_seen    INTEGER     NOT NULL DEFAULT 0,
    files_loaded  INTEGER     NOT NULL DEFAULT 0,
    files_failed  INTEGER     NOT NULL DEFAULT 0,
    files_skipped INTEGER     NOT NULL DEFAULT 0,
    rows_loaded   INTEGER     NOT NULL DEFAULT 0,
    rows_rejected INTEGER     NOT NULL DEFAULT 0,
    error_message TEXT
);

COMMENT ON TABLE  ops.ingestion_run IS 'One row per ingestion run. A run left as running with an old started_at crashed hard.';
COMMENT ON COLUMN ops.ingestion_run.source IS 'synthetic or csv_upload';
COMMENT ON COLUMN ops.ingestion_run.triggered_by IS 'cli, airflow or test';
COMMENT ON COLUMN ops.ingestion_run.rows_loaded IS 'Raw rows written to Bronze, accepted and rejected.';

-- Every batch remembers which run loaded it.
ALTER TABLE bronze.ingestion_batch ADD COLUMN run_id BIGINT REFERENCES ops.ingestion_run (run_id);
CREATE INDEX ix_ingestion_batch_run ON bronze.ingestion_batch (run_id);

-- The first page of the data-quality scorecard: one row per run.
CREATE VIEW ops.v_ingestion_quality AS
SELECT
    r.run_id,
    r.source,
    r.triggered_by,
    r.status,
    r.started_at,
    round(extract(epoch FROM r.finished_at - r.started_at)::numeric, 1)            AS duration_seconds,
    r.files_seen,
    r.files_loaded,
    r.files_failed,
    r.files_skipped,
    r.rows_loaded,
    r.rows_rejected,
    round(100.0 * r.files_loaded / nullif(r.files_loaded + r.files_failed, 0), 2)  AS file_success_pct,
    round(100.0 * r.rows_rejected / nullif(r.rows_loaded, 0), 2)                   AS invalid_row_pct,
    round(100.0 * coalesce(d.duplicates, 0) / nullif(r.rows_loaded, 0), 2)         AS duplicate_row_pct
FROM ops.ingestion_run r
LEFT JOIN (
    SELECT b.run_id, count(*) AS duplicates
    FROM quarantine.rejected_record q
    JOIN bronze.ingestion_batch b ON b.batch_id = q.batch_id
    WHERE q.rule_name = 'duplicate_line'
    GROUP BY b.run_id
) d ON d.run_id = r.run_id;