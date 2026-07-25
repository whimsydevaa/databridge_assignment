#Schema introspection: turns the live SQLite schema into compact text for the LLM prompt.
#This is regenerated fresh each run (not hardcoded) so it never drifts from the actual database file.

import sqlite3
from app.db import get_readonly_connection

SAMPLE_ROWS_PER_TABLE = 2


def _get_tables(conn: sqlite3.Connection) -> list[str]:
    cur = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    return [row[0] for row in cur.fetchall()]


def _get_columns(conn: sqlite3.Connection, table: str) -> list[dict]:
    cur = conn.execute(f'PRAGMA table_info("{table}")')
    # cid, name, type, notnull, dflt_value, pk
    return [
        {"name": row[1], "type": row[2], "pk": bool(row[5])}
        for row in cur.fetchall()
    ]


def _get_foreign_keys(conn: sqlite3.Connection, table: str) -> list[dict]:
    cur = conn.execute(f'PRAGMA foreign_key_list("{table}")')
    # id, seq, table, from, to, on_update, on_delete, match
    return [
        {"column": row[3], "references_table": row[2], "references_column": row[4]}
        for row in cur.fetchall()
    ]


def _get_sample_rows(conn: sqlite3.Connection, table: str, n: int) -> list[dict]:
    cur = conn.execute(f'SELECT * FROM "{table}" LIMIT {n}')
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def build_schema_text(conn: sqlite3.Connection | None = None) -> str:

    #Returns a compact, human/LLM-readable description of the full schema: for each table -> columns (with type + PK/FK markers) and a few sample rows.

    owns_conn = conn is None
    if owns_conn:
        conn = get_readonly_connection()

    try:
        lines = []
        for table in _get_tables(conn):
            columns = _get_columns(conn, table)
            fks = {fk["column"]: fk for fk in _get_foreign_keys(conn, table)}

            lines.append(f"TABLE {table}")
            for col in columns:
                marker = ""
                if col["pk"]:
                    marker = "  [PK]"
                elif col["name"] in fks:
                    fk = fks[col["name"]]
                    marker = f"  [FK -> {fk['references_table']}.{fk['references_column']}]"
                lines.append(f"  - {col['name']} ({col['type']}){marker}")

            samples = _get_sample_rows(conn, table, SAMPLE_ROWS_PER_TABLE)
            if samples:
                lines.append(f"  sample rows:")
                for row in samples:
                    lines.append(f"    {row}")
            lines.append("")  # blank line between tables

        return "\n".join(lines)
    finally:
        if owns_conn:
            conn.close()


if __name__ == "__main__":
    # quick manual check
    print(build_schema_text())
