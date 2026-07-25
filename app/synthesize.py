"""
LLM Call 2 (conditional): result rows -> natural-language answer.

Design decision: NOT every result goes through the LLM. If the query returned
exactly one row with at most two columns (a scalar or a small tuple -- e.g.
COUNT(*), a single SUM), we format it deterministically in plain Python
instead of calling the model. Routing a number the code already has correctly
through an LLM just to have it restate that number adds latency, cost, and a
real risk (the model mistyping/paraphrasing the value) for zero benefit. This
is a grounding decision, not just an optimization: fewer LLM hops between the
database and the user means fewer chances for a number to drift.

For anything richer (multiple rows, or a result that benefits from narrative
-- e.g. "which country leads and by how much"), we do call the LLM, but we
constrain it hard: it only ever sees the question, the SQL that ran, and the
actual rows returned. It never sees the schema and is explicitly instructed
not to state anything not present in the rows. This keeps the "explainer"
call from being able to hallucinate facts the "interpreter" call (nl_to_sql)
never established.
"""

from app.llm_client import get_client, MODEL_NAME

SYSTEM_PROMPT = """You are summarizing real query results for a user who asked a \
natural-language question. You will be given the original question, the SQL \
query that was run, and the actual result rows.

Rules:
- State ONLY facts present in the result rows below. Do not add outside knowledge.
- Do not perform additional calculations beyond what's directly readable from \
  the rows (e.g. don't compute a percentage that isn't already a column, unless \
  it's simple arithmetic directly on the numbers shown).
- If the rows are empty, say clearly that the query returned no results -- do \
  not invent a plausible-sounding answer.
- Be concise: a sentence or two, plus a short list/table if that's clearer than \
  prose for multi-row results.
- Do not mention SQL, tables, or column names unless the user's question was \
  itself about the schema -- talk about the business result, not the query \
  mechanics.
"""


def _is_trivial_scalar(rows: list[dict]) -> bool:  #for trivial retrievals
    return len(rows) == 1 and len(rows[0]) <= 2


def _format_scalar_answer(question: str, rows: list[dict]) -> str:
    row = rows[0]
    parts = [f"{col}: {value}" for col, value in row.items()]
    return "Result — " + ", ".join(parts)


def synthesize_answer(question: str, sql: str, rows: list[dict]) -> str:
    if not rows:
        return "The query ran successfully but returned no results."

    if _is_trivial_scalar(rows):
        return _format_scalar_answer(question, rows)

    client = get_client()
    response = client.chat.completions.create(
        model=MODEL_NAME,
        temperature=0,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Question: {question}\n\n"
                    f"SQL that was run: {sql}\n\n"
                    f"Result rows: {rows}"
                ),
            },
        ],
    )
    return response.choices[0].message.content.strip()
