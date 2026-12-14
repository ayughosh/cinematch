import os

import psycopg2


def get_db_connection():
    """Connect using DATABASE_URL, or the POSTGRES_* variables from .env."""
    db_url = os.environ.get("DATABASE_URL")
    if db_url:
        return psycopg2.connect(db_url)
    password = os.environ.get("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError(
            "Set DATABASE_URL or POSTGRES_PASSWORD in .env (see .env.example)."
        )
    return psycopg2.connect(
        dbname=os.environ.get("POSTGRES_DB", "cinematch"),
        user=os.environ.get("POSTGRES_USER", "postgres"),
        password=password,
        host=os.environ.get("POSTGRES_HOST", "localhost"),
        port=os.environ.get("POSTGRES_PORT", "5432"),
    )
