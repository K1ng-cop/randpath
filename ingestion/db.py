"""Shared Postgres connection, configured from .env."""
import os

import psycopg
from dotenv import load_dotenv

load_dotenv()


def conninfo() -> str:
    return (
        f"host={os.getenv('POSTGRES_HOST', 'localhost')} "
        f"port={os.environ['POSTGRES_PORT']} "
        f"dbname={os.environ['POSTGRES_DB']} "
        f"user={os.environ['POSTGRES_USER']} "
        f"password={os.environ['POSTGRES_PASSWORD']}"
    )


def connect(autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(conninfo(), autocommit=autocommit)
