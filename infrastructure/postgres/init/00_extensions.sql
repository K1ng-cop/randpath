-- Runs once, on first start with an empty volume.
-- pgcrypto gives us digest() for transaction hashes later.
CREATE EXTENSION IF NOT EXISTS pgcrypto;
