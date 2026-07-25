#Executes already-validated SQL and returns rows as plain dicts.
import sqlite3
from dataclasses import dataclass

from app.db import get_readonly_connection


@dataclass
class ExecutionResult:
    ok: bool
    rows: list[dict] | None = None
    error: str | None = None


def execute_safe_sql(sql: str) -> ExecutionResult:
    #this Executes `sql` (assumed already validated) against a fresh read-only connection and returns the result rows as a list of dicts.

    try:
        conn = get_readonly_connection()
    except FileNotFoundError as e:
        return ExecutionResult(ok=False, error=str(e))

    try:
        cur = conn.execute(sql)
        rows = [dict(row) for row in cur.fetchall()]
        return ExecutionResult(ok=True, rows=rows)
    except sqlite3.Error as e:
        # Covers cases the validator can't fully catch ahead of time, e.g. a
        # column name that doesn't exist on an otherwise-valid table.
        return ExecutionResult(ok=False, error=f"Database error: {e}")
    finally:
        conn.close()
