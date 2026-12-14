"""Bounded pool with transactions and a genuinely unprivileged reader role."""

import logging
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .errors import APIError


class SafePoolLog(logging.Filter):
    def filter(self, record):
        record.msg, record.args = "Database pool event", ()
        record.exc_info = None
        return True


logging.getLogger("psycopg.pool").addFilter(SafePoolLog())


def check_reader(conn):
    row = conn.execute("""SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication
        OR EXISTS (SELECT 1 FROM pg_namespace WHERE nspname='flood'
                   AND nspowner=(SELECT oid FROM pg_roles WHERE rolname=current_user))
        OR EXISTS (SELECT 1 FROM pg_tables WHERE schemaname='flood' AND
            (tableowner=current_user OR has_table_privilege(
                current_user,quote_ident(schemaname)||'.'||quote_ident(tablename),
                'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')))
        OR has_schema_privilege(current_user,'flood','CREATE') AS unsafe
        FROM pg_roles WHERE rolname=current_user""").fetchone()
    if not row or row["unsafe"]:
        raise APIError(503, "unsafe_database_role", "Configure a SELECT-only database role")


class Database:
    def __init__(self, settings):
        self.pool = None
        self.settings = settings

    def open(self):
        if not self.settings.database_url.get_secret_value():
            return
        self.pool = ConnectionPool(
            self.settings.database_url.get_secret_value(),
            min_size=self.settings.pool_min,
            max_size=self.settings.pool_max,
            timeout=self.settings.pool_timeout,
            max_waiting=32,
            open=False,
            kwargs={
                "row_factory": dict_row,
                "connect_timeout": 3,
                "options": "-c default_transaction_read_only=on -c statement_timeout="
                + str(self.settings.statement_timeout_ms),
            },
        )
        # psycopg logs connection failures including parts of a DSN by default.
        self.pool.open()

    def close(self):
        if self.pool:
            self.pool.close()

    @contextmanager
    def connection(self):
        if self.pool is None:
            raise APIError(503, "database_unavailable", "Database is unavailable")
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            check_reader(conn)
            yield conn

    def ready(self):
        with self.connection() as conn:
            row = conn.execute("""SELECT count(*) AS n FROM flood.cities""").fetchone()
            conn.execute("SELECT PostGIS_Version()")
            ledger = conn.execute("""SELECT count(*) AS n FROM flood.schema_migrations
                WHERE version='001_initial.sql'""").fetchone()
            conn.execute("SELECT run_pk,model_id,classification_id FROM flood.runs LIMIT 0")
            conn.execute("SELECT sha256,raster_metadata FROM flood.assets LIMIT 0")
            if row["n"] != 4 or ledger["n"] != 1:
                raise APIError(503, "schema_unavailable", "Expected TG-24 schema is unavailable")
