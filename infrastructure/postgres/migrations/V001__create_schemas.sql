CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;
CREATE SCHEMA IF NOT EXISTS quarantine;

COMMENT ON SCHEMA bronze     IS 'Raw records exactly as received. Append-only.';
COMMENT ON SCHEMA silver     IS 'Validated, standardised, deduplicated records. Owned by dbt.';
COMMENT ON SCHEMA gold       IS 'Star schema and business marts. Owned by dbt.';
COMMENT ON SCHEMA quarantine IS 'Records that failed validation, with the rule they failed.';
