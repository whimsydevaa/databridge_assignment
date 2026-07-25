"""
SQL validator.

Design decision: validate at the AST level (via sqlglot), not by blacklisting
keywords in the raw SQL string. A string blacklist (e.g. reject if "DROP" in
sql.upper()) is trivially defeated by comments, whitespace tricks, or string
literals that happen to contain the word. Walking the parsed AST for specific
node types (Insert, Update, Delete, Drop, Alter, Create, Attach, Pragma,
Command) is far more robust because it reasons about what the query actually
*does*, not what substrings appear in it.

This is one layer of defense; db.py's read-only connection is the other
(see db.py docstring). Neither layer alone is trusted completely.
"""

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

MAX_ROW_LIMIT = 1000

# AST node types that indicate anything other than a pure read.
FORBIDDEN_NODE_TYPES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Attach,
    exp.Pragma,
    exp.Command,  # catches VACUUM, REINDEX, and other non-standard statements
    exp.TruncateTable,
)


@dataclass
class ValidationResult:
    ok: bool
    safe_sql: str | None = None  # SQL to actually execute (with LIMIT injected)
    error: str | None = None


def validate_and_prepare(sql: str, known_tables: set[str]) -> ValidationResult:
    """
    Validates that `sql` is a single, read-only SELECT statement referencing
    only known tables, and returns a version with a LIMIT clause injected if
    one wasn't already present.
    """
    sql = sql.strip().rstrip(";")

    try:
        statements = sqlglot.parse(sql, read="sqlite")
    except Exception as e:
        return ValidationResult(ok=False, error=f"SQL failed to parse: {e}")

    # Reject empty or multi-statement input (blocks statement stacking, e.g.
    # "SELECT 1; DROP TABLE Customer").
    statements = [s for s in statements if s is not None]
    if len(statements) == 0:
        return ValidationResult(ok=False, error="No SQL statement found.")
    if len(statements) > 1:
        return ValidationResult(ok=False, error="Only a single statement is allowed.")

    stmt = statements[0]

    # Root must be a SELECT (a CTE like `WITH x AS (...) SELECT ...` parses
    # with a Select node at the root too, so this covers both cases).
    if not isinstance(stmt, exp.Select):
        return ValidationResult(
            ok=False,
            error=f"Only SELECT statements are allowed, got {type(stmt).__name__}.",
        )

    # Walk the whole tree (not just the root) for forbidden node types, in
    # case something dangerous is nested inside a subquery.
    for node in stmt.walk():
        node_obj = node[0] if isinstance(node, tuple) else node
        if isinstance(node_obj, FORBIDDEN_NODE_TYPES):
            return ValidationResult(
                ok=False,
                error=f"Disallowed operation detected: {type(node_obj).__name__}",
            )

    # Restrict to known tables (defends against hallucinated table names and
    # gives us a clearer error than a raw sqlite3.OperationalError would).
    # CTE aliases (e.g. the `t` in `WITH t AS (...) SELECT * FROM t`) are not
    # real tables and must be excluded from this check.
    cte_aliases = {cte.alias for cte in stmt.find_all(exp.CTE)}
    referenced_tables = {t.name for t in stmt.find_all(exp.Table)}
    unknown = referenced_tables - known_tables - cte_aliases
    if unknown:
        return ValidationResult(
            ok=False,
            error=f"Query references unknown table(s): {', '.join(sorted(unknown))}",
        )

    # Enforce a row cap. If the query already has a LIMIT, respect it only if
    # it's <= MAX_ROW_LIMIT; otherwise clamp it down.
    existing_limit = stmt.args.get("limit")
    if existing_limit is None:
        stmt = stmt.limit(MAX_ROW_LIMIT)
    else:
        try:
            limit_value = int(existing_limit.expression.this)
            if limit_value > MAX_ROW_LIMIT:
                stmt.set("limit", exp.Limit(expression=exp.Literal.number(MAX_ROW_LIMIT)))
        except (AttributeError, ValueError):
            # Can't confidently parse the existing limit value -> clamp it to be safe.
            stmt.set("limit", exp.Limit(expression=exp.Literal.number(MAX_ROW_LIMIT)))

    return ValidationResult(ok=True, safe_sql=stmt.sql(dialect="sqlite"))
