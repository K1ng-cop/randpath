"""Shared test fixtures."""
import json
from pathlib import Path

import pytest

from ingestion.sources.synthetic.generator import generate


@pytest.fixture(scope="session")
def synthetic(tmp_path_factory) -> tuple[Path, dict]:
    """A small synthetic dataset and its manifest, generated once per test run."""
    out = tmp_path_factory.mktemp("synthetic-shared") / "output"
    generate(customers=20, months=6, end="2026-10", seed=42, issue_rate=0.02, out=out)
    return out, json.loads((out / "manifest.json").read_text())



@pytest.fixture
def db():
    """A connection whose changes are rolled back after each test, so tests leave no data behind."""
    import psycopg

    from ingestion.db import connect

    try:
        conn = connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres is not running: start it with docker compose up -d")
    conn.execute("SELECT 1")  # opens a transaction; the loader's own transactions become savepoints inside it
    yield conn
    conn.rollback()
    conn.close()
