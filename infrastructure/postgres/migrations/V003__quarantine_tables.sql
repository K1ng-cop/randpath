CREATE TABLE quarantine.rejected_record (
    rejected_record_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id           BIGINT      NOT NULL REFERENCES bronze.ingestion_batch (batch_id),
    raw_transaction_id BIGINT      REFERENCES bronze.raw_transaction (raw_transaction_id),
    source_row_number  INTEGER,
    raw_line           TEXT,
    rule_name          TEXT        NOT NULL,
    error_detail       TEXT        NOT NULL,
    rejected_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at        TIMESTAMPTZ,
    resolution_note    TEXT
);

CREATE INDEX ix_rejected_record_batch ON quarantine.rejected_record (batch_id);

COMMENT ON TABLE  quarantine.rejected_record IS 'Every validation failure, never silently dropped.';
COMMENT ON COLUMN quarantine.rejected_record.raw_transaction_id IS 'Set when the line reached Bronze but failed a rule.';
COMMENT ON COLUMN quarantine.rejected_record.raw_line IS 'Set when the line could not be parsed into Bronze at all.';
