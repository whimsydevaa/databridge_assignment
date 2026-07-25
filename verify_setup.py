"""
Quick sanity check for local setup. Run with:
    python3 verify_setup.py

Confirms: DB loads, is read-only, schema introspection works, validator
catches both safe and unsafe SQL, executor returns real rows.
"""

from app.db import get_readonly_connection
from app.schema import build_schema_text, _get_tables
from app.validator import validate_and_prepare
from app.executor import execute_safe_sql


def check(label, condition):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {label}")
    return condition


def main():
    all_ok = True

    # 1. DB connects and is genuinely read-only
    conn = get_readonly_connection()
    all_ok &= check("DB connects", conn is not None)

    write_blocked = False
    try:
        conn.execute("DELETE FROM Customer WHERE CustomerId = 1")
    except Exception:
        write_blocked = True
    all_ok &= check("Writes are blocked", write_blocked)

    # 2. Schema introspection produces something non-trivial
    schema_text = build_schema_text(conn)
    all_ok &= check(
        "Schema text mentions Customer and Invoice tables",
        "TABLE Customer" in schema_text and "TABLE Invoice" in schema_text,
    )

    # 3. Validator: safe query passes, dangerous query is blocked
    known_tables = set(_get_tables(conn))
    safe = validate_and_prepare("SELECT COUNT(*) FROM Customer", known_tables)
    all_ok &= check("Validator accepts a safe SELECT", safe.ok)

    dangerous = validate_and_prepare("DROP TABLE Customer", known_tables)
    all_ok &= check("Validator rejects DROP TABLE", not dangerous.ok)

    # 4. Executor returns real rows for a validated query
    result = execute_safe_sql(safe.safe_sql)
    all_ok &= check(
        "Executor returns expected customer count (59)",
        result.ok and result.rows[0]["COUNT(*)"] == 59,
    )

    conn.close()

    print()
    print("ALL CHECKS PASSED" if all_ok else "SOME CHECKS FAILED -- see above")


if __name__ == "__main__":
    main()
