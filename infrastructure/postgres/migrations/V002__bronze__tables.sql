-- One row per arrival: a CSV upload, a manual-entry session or a synthetic load.
CREATE TABLE bronze.ingestion_batch (
    batch_id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id           UUID        NOT NULL,
    source_system         TEXT        NOT NULL,
    batch_type            TEXT        NOT NULL
                          CHECK (batch_type IN ('csv_upload', 'manual_entry', 'synthetic')),
    original_filename     TEXT,
    source_columns        TEXT[],
    content_sha256        CHAR(64)    NOT NULL,
    file_size_bytes       BIGINT,
    source_schema_version TEXT        NOT NULL,
    row_count             INTEGER,
    status                TEXT        NOT NULL DEFAULT 'received'
                          CHECK (status IN ('received', 'loaded', 'failed')),
    received_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    loaded_at             TIMESTAMPTZ,
    CONSTRAINT uq_batch_customer_content UNIQUE (customer_id, content_sha256)
);

COMMENT ON TABLE  bronze.ingestion_batch IS 'One row per arrival of source data.';
COMMENT ON COLUMN bronze.ingestion_batch.source_system  IS 'e.g. capitec_csv, fnb_csv, manual, synthetic';
COMMENT ON COLUMN bronze.ingestion_batch.source_columns IS 'Original header order, since JSONB does not keep key order.';
COMMENT ON COLUMN bronze.ingestion_batch.content_sha256 IS 'SHA-256 of the file bytes; blocks loading the same file twice.';

-- One row per source line, every value kept as text exactly as received.
CREATE TABLE bronze.raw_transaction (
    raw_transaction_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id           BIGINT      NOT NULL REFERENCES bronze.ingestion_batch (batch_id),
    source_row_number  INTEGER     NOT NULL,
    raw_record         JSONB       NOT NULL,
    row_sha256         CHAR(64)    NOT NULL,
    ingested_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_raw_batch_row UNIQUE (batch_id, source_row_number)
);

CREATE INDEX ix_raw_transaction_row_sha ON bronze.raw_transaction (row_sha256);

COMMENT ON TABLE  bronze.raw_transaction IS 'Raw statement lines. Append-only.';
COMMENT ON COLUMN bronze.raw_transaction.row_sha256 IS 'Hash of the normalised line; used by Silver to find duplicates across overlapping statements.';

-- Append-only guard. DELETE is allowed only inside a deliberate purge.
CREATE FUNCTION bronze.block_modification() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND current_setting('randpath.allow_purge', true) = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'bronze.% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP;
END;
$$;

CREATE TRIGGER trg_raw_transaction_no_update_delete
    BEFORE UPDATE OR DELETE ON bronze.raw_transaction
    FOR EACH ROW EXECUTE FUNCTION bronze.block_modification();

CREATE TRIGGER trg_raw_transaction_no_truncate
    BEFORE TRUNCATE ON bronze.raw_transaction
    FOR EACH STATEMENT EXECUTE FUNCTION bronze.block_modification();