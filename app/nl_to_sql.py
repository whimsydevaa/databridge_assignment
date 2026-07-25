import json
from dataclasses import dataclass

from app.llm_client import get_client, MODEL_NAME
from app.schema import build_schema_text

SYSTEM_PROMPT = """You are a careful SQL analyst. You translate natural-language \
questions into a single read-only SQLite SELECT query against the schema provided \
below, OR you decline to write a query if the question can't be safely/correctly \
answered.

SCHEMA:
{schema}

IMPORTANT: the "sample rows" shown for each table are a small illustrative preview \
(a handful of rows) to show you the data FORMAT (e.g. how names, countries, or \
dates are written) -- they are NOT the complete contents of the table. A specific \
value (an artist name, a city, etc.) not appearing in the sample rows does NOT mean \
it doesn't exist in the full table. Never treat "not in the sample" as "doesn't \
exist" or as a reason to call something ambiguous/unanswerable. If a question asks \
about a specific named entity (an artist, a customer, a city...), write the query \
with the appropriate WHERE filter and let execution tell you whether it exists --   \
zero rows returned is a completely normal, valid outcome, not an error.

You must call the submit_query_plan function with exactly one of these three \
outcomes:

- status="ok": the question has exactly one reasonable interpretation given the \
  schema, and you can write a correct SQL query for it. Provide "sql".
- status="ambiguous": the question has multiple reasonable interpretations that \
  would produce materially different answers (e.g. "best customer" could mean \
  highest total spend, most orders, or most recent order). Do NOT guess or pick \
  a default. Provide "clarifying_question" asking the user to disambiguate.
- status="unanswerable": the schema does not contain the data needed to answer \
  this question at all (e.g. asking about profit margin when there is no cost \
  column, or streaming data when there is no usage-log table). Provide "reason".

Rules for SQL when status="ok":
- SQLite dialect. SELECT statements only.
- Use only tables and columns that appear in the schema above. Never invent one.
- Prefer explicit column names over SELECT *.
- Do not include a trailing semicolon.
- When computing a customer's or entity's total spend/revenue, join through the \
  Invoice table's Total column (already the per-invoice total) rather than \
  re-summing InvoiceLine.UnitPrice * Quantity per line -- summing at the \
  InvoiceLine level after a join can double-count rows if the join fans out. \
  Prefer the simplest join path that avoids row duplication.
- If the question asks "how much", "how many", or otherwise implies a specific \
  number in the answer (not just an identity like a name), that number MUST \
  appear in the SELECT clause -- do not use an aggregate only inside ORDER BY \
  and omit it from SELECT. E.g. for "which employee generated the most revenue, \
  and how much", SELECT both the employee identity AND the revenue total, not \
  just the identity.

Be conservative: if you are not confident the question maps to exactly one \
query, prefer status="ambiguous" over guessing.
"""

SUBMIT_QUERY_PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {
            "type": "string",
            "enum": ["ok", "ambiguous", "unanswerable"],
        },
        "sql": {
            "type": "string",
            "description": "The SQLite SELECT query. Required if status is 'ok'.",
        },
        "clarifying_question": {
            "type": "string",
            "description": "Question to ask the user. Required if status is 'ambiguous'.",
        },
        "reason": {
            "type": "string",
            "description": "Why this can't be answered from the data. Required if status is 'unanswerable'.",
        },
    },
    "required": ["status"],
}

SUBMIT_QUERY_PLAN_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_query_plan",
        "description": "Submit the result of interpreting the user's question.",
        "parameters": SUBMIT_QUERY_PLAN_SCHEMA,
    },
}


@dataclass
class QueryPlan:
    status: str  # "ok" | "ambiguous" | "unanswerable"
    sql: str | None = None
    clarifying_question: str | None = None
    reason: str | None = None


def get_query_plan(question: str, schema_text: str | None = None) -> QueryPlan:
    """
    Sends the question + schema to Gemini, forces a submit_query_plan function
    call, and returns a QueryPlan. Raises RuntimeError if the model fails to
    call the function at all (should be rare given mode=ANY, but we don't
    trust that blindly).
    """
    if schema_text is None:
        schema_text = build_schema_text()

    client = get_client()

    response = client.chat.completions.create(
        model=MODEL_NAME,
        temperature=0,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT.format(schema=schema_text)},
            {"role": "user", "content": question},
        ],
        tools=[SUBMIT_QUERY_PLAN_TOOL],
        tool_choice={
            "type": "function",
            "function": {"name": "submit_query_plan"},
        },
    )

    call = _extract_tool_call(response)
    if call is None:
        raise RuntimeError(
            "Model did not return a submit_query_plan call. "
            f"Raw response: {response}"
        )

    args = json.loads(call.function.arguments)
    status = args.get("status")

    if status not in ("ok", "ambiguous", "unanswerable"):
        # Weaker models occasionally produce a malformed tool call (e.g.
        # missing the required "status" field entirely). Retry once with a
        # more explicit nudge before giving up -- this is a real reliability
        # gap in smaller/local models we observed directly (see WRITTEN.md),
        # not something we should silently paper over, but also not worth
        # failing the whole question on a single flaky call.
        retry_response = client.chat.completions.create(
            model=MODEL_NAME,
            temperature=0,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT.format(schema=schema_text)},
                {"role": "user", "content": question},
                {
                    "role": "user",
                    "content": (
                        "Your previous tool call was missing or had an invalid "
                        "'status' field. You MUST call submit_query_plan with a "
                        "'status' field set to exactly one of: 'ok', 'ambiguous', "
                        "'unanswerable'."
                    ),
                },
            ],
            tools=[SUBMIT_QUERY_PLAN_TOOL],
            tool_choice={"type": "function", "function": {"name": "submit_query_plan"}},
        )
        retry_call = _extract_tool_call(retry_response)
        if retry_call is None:
            raise RuntimeError("Model did not return a submit_query_plan call on retry.")
        args = json.loads(retry_call.function.arguments)
        status = args.get("status")
        if status not in ("ok", "ambiguous", "unanswerable"):
            raise RuntimeError(f"Model returned an invalid status even after retry: {status!r}")

    return QueryPlan(
        status=status,
        sql=args.get("sql"),
        clarifying_question=args.get("clarifying_question"),
        reason=args.get("reason"),
    )


def _extract_tool_call(response):
    """Pulls the first tool call out of an OpenAI-compatible response, or None."""
    message = response.choices[0].message
    if not message.tool_calls:
        return None
    return message.tool_calls[0]
