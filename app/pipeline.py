"""
Flow:
    question
      -> nl_to_sql.get_query_plan()          [LLM call 1]
      -> if status != "ok": short-circuit, return immediately (no execution)
      -> validator.validate_and_prepare()     [pure code, safety]
      -> if invalid: short-circuit, return a clear error (not a guess)
      -> executor.execute_safe_sql()          [runs the query]
      -> if execution fails: short-circuit, return a clear error
      -> synthesize.synthesize_answer()       [LLM call 2, only if rows aren't trivial]
"""

from dataclasses import dataclass, field

from app.nl_to_sql import get_query_plan
from app.validator import validate_and_prepare
from app.executor import execute_safe_sql
from app.synthesize import synthesize_answer
from app.schema import build_schema_text, _get_tables
from app.db import get_readonly_connection


@dataclass
class PipelineResult:
    status: str  # "ok" | "ambiguous" | "unanswerable" | "error"
    question: str
    answer: str | None = None
    sql: str | None = None
    rows: list[dict] = field(default_factory=list)
    clarifying_question: str | None = None
    reason: str | None = None  # populated for "unanswerable" and "error"


def answer_question(question: str) -> PipelineResult:
    # Build schema text and known-table set once per call. Both are cheap
    # (local SQLite metadata queries), and building them fresh means we
    # never answer against a stale view of the schema.
    conn = get_readonly_connection()
    try:
        schema_text = build_schema_text(conn)
        known_tables = set(_get_tables(conn))
    finally:
        conn.close()

    # --- LLM call 1: interpret the question ---
    plan = get_query_plan(question, schema_text=schema_text)

    if plan.status == "ambiguous":
        return PipelineResult(
            status="ambiguous",
            question=question,
            clarifying_question=plan.clarifying_question,
        )

    if plan.status == "unanswerable":
        return PipelineResult(
            status="unanswerable",
            question=question,
            reason=plan.reason,
        )

    # status == "ok" from here on
    if not plan.sql:
        return PipelineResult(
            status="error",
            question=question,
            reason="Model reported status=ok but did not provide SQL.",
        )

    # --- Validate before executing anything ---
    validation = validate_and_prepare(plan.sql, known_tables)
    if not validation.ok:
        return PipelineResult(
            status="error",
            question=question,
            sql=plan.sql,
            reason=f"Query failed validation: {validation.error}",
        )

    # --- Execute ---
    execution = execute_safe_sql(validation.safe_sql)
    if not execution.ok:
        return PipelineResult(
            status="error",
            question=question,
            sql=validation.safe_sql,
            reason=f"Query failed to execute: {execution.error}",
        )

    # --- LLM call 2 (conditional): synthesize a natural-language answer ---
    answer_text = synthesize_answer(question, validation.safe_sql, execution.rows)

    return PipelineResult(
        status="ok",
        question=question,
        answer=answer_text,
        sql=validation.safe_sql,
        rows=execution.rows,
    )
