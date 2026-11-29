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
