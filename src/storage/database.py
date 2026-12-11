"""Transactional, checksum-locked migrations and explicit database connections."""

import hashlib
import os
from pathlib import Path

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

MIGRATIONS = Path(__file__).with_name("migrations")


def connect(dsn=None):
    value = dsn or os.environ.get("FLOOD_DATABASE_URL")
    if not value:
        raise ValueError("Set FLOOD_DATABASE_URL (never commit credentials)")
    return psycopg.connect(value, row_factory=dict_row, connect_timeout=10)


def migrate(connection, directory=MIGRATIONS):
    if connection.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("Migrations require an idle connection")
    files = sorted(Path(directory).glob("[0-9][0-9][0-9]_*.sql"))
    if not files or len({p.name[:3] for p in files}) != len(files):
        raise ValueError("Missing or duplicate migration versions")
    applied = []
    with connection.transaction():
        connection.execute("SELECT pg_advisory_xact_lock(240024)")
        connection.execute("CREATE SCHEMA IF NOT EXISTS flood")
        connection.execute("""CREATE TABLE IF NOT EXISTS flood.schema_migrations (
            version text PRIMARY KEY, sha256 text NOT NULL,
            applied_at timestamptz NOT NULL DEFAULT clock_timestamp())""")
        saved = {
            row["version"]: row["sha256"]
            for row in connection.execute("SELECT version,sha256 FROM flood.schema_migrations")
        }
        names = {p.name for p in files}
        if saved.keys() - names:
            raise ValueError("Database has unknown migrations")
        pending_seen = False
        for path in files:
            payload = path.read_bytes()
            checksum = hashlib.sha256(payload).hexdigest()
            if path.name in saved:
                if saved[path.name] != checksum or pending_seen:
                    raise ValueError("Migration checksum/order drift")
                continue
            pending_seen = True
            connection.execute(payload.decode("utf-8"), prepare=False)
            connection.execute(
                "INSERT INTO flood.schema_migrations(version,sha256) VALUES (%s,%s)",
                (path.name, checksum),
            )
            applied.append(path.name)
    return applied
