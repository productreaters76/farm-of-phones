"""Thread-safe PostgreSQL 17 SQL adapter (`psycopg` v3) with isolated schema support
and lightweight in-memory SQLite fallback for pure offline unit tests.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal, Protocol

import psycopg
from psycopg.rows import dict_row

DatabaseBackendKind = Literal["postgresql", "sqlite"]

_VALID_PG_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def validate_pg_schema_name(schema: str) -> str:
    """Validate a PostgreSQL schema identifier strictly against SQL injection."""
    cleaned = (schema or "public").strip()
    if not _VALID_PG_IDENT_RE.match(cleaned):
        raise ValueError(f"Некорректное имя схемы PostgreSQL: {schema!r}")
    return cleaned


class SqlAdapter(Protocol):
    """Normalized relational SQL execution interface using `%s` parameter placeholders."""

    @property
    def backend_kind(self) -> DatabaseBackendKind: ...

    def execute(self, sql_pg: str, params: Sequence[Any] = ()) -> int: ...

    def fetchone(self, sql_pg: str, params: Sequence[Any] = ()) -> dict[str, Any] | None: ...

    def fetchall(self, sql_pg: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]: ...

    def close(self) -> None: ...


class PostgresSqlAdapter:
    """Production PostgreSQL 17 adapter with automatic reconnection and schema isolation."""

    def __init__(self, dsn: str, *, schema: str = "public") -> None:
        cleaned_dsn = dsn.strip()
        if not cleaned_dsn.startswith(("postgresql://", "postgres://")):
            raise ValueError("Ожидается PostgreSQL DSN (postgresql://...)")
        self._dsn = cleaned_dsn
        self._schema = validate_pg_schema_name(schema)
        self._lock = threading.RLock()
        self._conn: psycopg.Connection[dict[str, Any]] | None = None
        self._ensure_conn_locked()

    @property
    def backend_kind(self) -> DatabaseBackendKind:
        return "postgresql"

    @property
    def schema(self) -> str:
        return self._schema

    def _ensure_conn_locked(self) -> psycopg.Connection[dict[str, Any]]:
        if self._conn is not None and not self._conn.closed:
            return self._conn
        conn: psycopg.Connection[dict[str, Any]] = psycopg.connect(
            self._dsn,
            autocommit=True,
            row_factory=dict_row,
            connect_timeout=10,
        )
        if self._schema != "public":
            conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{self._schema}"')
            conn.execute(f'SET search_path TO "{self._schema}", public')
        else:
            conn.execute("SET search_path TO public")
        self._conn = conn
        return conn

    def _run_with_retry_locked(
        self,
        sql_pg: str,
        params: Sequence[Any],
        mode: Literal["exec", "one", "all"],
    ) -> Any:
        tup = tuple(params)
        for attempt in range(2):
            conn = self._ensure_conn_locked()
            try:
                with conn.cursor() as cur:
                    cur.execute(sql_pg, tup)
                    if mode == "exec":
                        return max(0, cur.rowcount)
                    if mode == "one":
                        row = cur.fetchone()
                        return dict(row) if row is not None else None
                    rows = cur.fetchall()
                    return [dict(r) for r in rows]
            except psycopg.OperationalError:
                if self._conn is not None:
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                    self._conn = None
                if attempt == 1:
                    raise
        return None

    def execute(self, sql_pg: str, params: Sequence[Any] = ()) -> int:
        with self._lock:
            res = self._run_with_retry_locked(sql_pg, params, "exec")
            return int(res or 0)

    def fetchone(self, sql_pg: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        with self._lock:
            res = self._run_with_retry_locked(sql_pg, params, "one")
            return res if isinstance(res, dict) else None

    def fetchall(self, sql_pg: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            res = self._run_with_retry_locked(sql_pg, params, "all")
            return list(res) if isinstance(res, list) else []

    def close(self) -> None:
        with self._lock:
            if self._conn is not None and not self._conn.closed:
                self._conn.close()
            self._conn = None


class SqliteFallbackAdapter:
    """Lightweight in-memory/temp adapter used strictly by offline unit tests without `dsn`."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        if db_path is not None:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            target = str(db_path)
        else:
            target = ":memory:"
        self._conn = sqlite3.connect(target, check_same_thread=False, timeout=15.0)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA busy_timeout=15000;")

    @property
    def backend_kind(self) -> DatabaseBackendKind:
        return "sqlite"

    @staticmethod
    def _to_qmark(sql_pg: str) -> str:
        return sql_pg.replace("%s", "?")

    def execute(self, sql_pg: str, params: Sequence[Any] = ()) -> int:
        with self._lock:
            cur = self._conn.execute(self._to_qmark(sql_pg), tuple(params))
            self._conn.commit()
            return max(0, cur.rowcount)

    def fetchone(self, sql_pg: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(self._to_qmark(sql_pg), tuple(params)).fetchone()
            return dict(row) if row is not None else None

    def fetchall(self, sql_pg: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(self._to_qmark(sql_pg), tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def build_sql_adapter(
    *,
    dsn: str | None = None,
    schema: str = "public",
    db_path: Path | None = None,
) -> SqlAdapter:
    """Instantiate `PostgresSqlAdapter` when a PostgreSQL DSN is provided, else test fallback."""
    cleaned_dsn = (dsn or "").strip()
    if cleaned_dsn:
        return PostgresSqlAdapter(cleaned_dsn, schema=schema)
    return SqliteFallbackAdapter(db_path=db_path)
