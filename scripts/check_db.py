"""Smoke test: can Python on the host reach RandPath's Postgres?"""
import os

import psycopg
from dotenv import load_dotenv

load_dotenv()

conninfo = (
    f"host=localhost port={os.environ['POSTGRES_PORT']} "
    f"dbname={os.environ['POSTGRES_DB']} "
    f"user={os.environ['POSTGRES_USER']} "
    f"password={os.environ['POSTGRES_PASSWORD']}"
)

with psycopg.connect(conninfo) as conn:
    version = conn.execute("SELECT version()").fetchone()[0]
    extensions = [r[0] for r in conn.execute("SELECT extname FROM pg_extension ORDER BY 1")]

print("Connected:", version.split(",")[0])
print("Extensions:", ", ".join(extensions))
