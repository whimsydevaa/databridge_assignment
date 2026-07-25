# Written Component

Presentation video of working cli: https://drive.google.com/file/d/1RjCfp0R3PeXiUVRorR4UMfjUOgaj4DEm/view?usp=sharing

## 7a. AI Usage Log

**Tools used:** Claude (Anthropic), used to get an idea for architecture design,
some code clarifications and debugging.(and some parts of this document :/)

**Examples of AI output I rejected or had to fix:**

1. **Deciding on the LLM API.** I tried to use Gemini's free tier but every 
   request came back with a `limit: 0` quota error, even
   with a freshly created key in a freshly created project. I couldn't fully identify 
   the cause and decided to switch due to time constraints.
   Moved to Ollama (local, free, no quota) instead, but its small local model
   (`llama3.1:8b`) proved unreliable at the structured tool-calling our
   pipeline depends on — the exact same question, at `temperature=0`,
   returned an "ok" status with an empty SQL field on one run and an
   incorrect "unanswerable" status on another. Then tried Groq (hosted,
   free tier, much stronger model) which worked well until its **daily**
   token cap (100,000 tokens/day) was exhausted by the cumulative cost of a
   day's worth of debugging and partial eval runs. Ended up building
   `llm_client.py` to switch providers via a `LLM_PROVIDER` env var, so we
   could fall back to Ollama for continued work without losing Groq as the
   higher-quality option once quota resets. Note: Ollama is slower because it runs
   locally on hardware which imposes a memory bandwidth, cause whenever I used Groq after
   a few hours, I could notice the speedup.

2. **Sample-row grounding caused a false refusal.** `schema.py` 
   includes a few sample rows per table so the model
   understands value formats. This backfired for "How many albums does Iron
   Maiden have?" — Iron Maiden wasn't in the Artist table's small sample, and
   the model incorrectly concluded it didn't exist, refusing the question as
   unanswerable instead of writing a `WHERE Name = 'Iron Maiden'` query and
   letting execution determine the true answer. Fixed by adding an explicit
   prompt instruction: sample rows are a format preview, not the complete
   table, and the model should never treat "not in the sample" as "doesn't
   exist."

3. **A quietly incomplete answer.** For "which customer has spent the most,
   and how much," the generated SQL correctly used `ORDER BY SUM(Total) DESC`
   to find the right customer, but never included that sum in the `SELECT`
   clause — so the answer had the right name and no number. This is a more
   dangerous failure than an outright wrong answer, since it still reads as
   complete and confident. Fixed with an explicit prompt rule: any aggregate
   used to answer a "how much"/"how many" question must appear in `SELECT`,
   not only in `ORDER BY`.

**What I would not be fully comfortable being grilled on without notice:**

1. **The eval harness's "is this correct?" checker is a simple pattern-matcher, not a rigorous grader.**
   It works by checking whether the expected number/word shows up somewhere in the returned rows (with a small margin of error for numbers) — it doesn't actually understand the meaning of the answer. This produced one real false alarm during development: for "what share of tracks are longer than 5 minutes," the AI gave a completely correct answer (30.5%), but our benchmark only expected the fraction form (0.305), so the checker wrongly marked it as failed. I fixed this by letting each question accept multiple valid forms of the same answer, but the deeper limitation is still there — this checker is looking for the right words/numbers to appear, not verifying the answer is *actually* correct in a deeper sense. I'd be upfront that this is a reasonable, practical check, not a guarantee.

2. **Safety relies on two separate, independent layers — not just one clever check.**
   Before any AI-written SQL is allowed to run, two things check it, completely independently:
   - **Layer one** (`validator.py`): the SQL is parsed into its actual structure (using a library called `sqlglot`) and rejected unless it's a single, plain `SELECT` (a read/lookup) touching only tables that really exist. This is different from just scanning the text for scary words like "DELETE" — checking the real structure can't be tricked by comments or clever formatting the way a simple text search could.
   - **Layer two** (`db.py`): even if layer one somehow missed something, the database connection itself is opened in "read-only" mode at the operating-system level — meaning it will physically refuse to change any data, no matter what SQL reaches it. I tested this directly: I deliberately tried to delete a row through this connection, and it failed with a clear "attempt to write a readonly database" error.
   The reason for two layers instead of one: if I only had the SQL-checking layer and it had a bug, there would be nothing left to stop a destructive query. Two independent layers means one of them failing doesn't mean disaster.

3. **A subtler risk that is only partly solved: a join can accidentally count things multiple times.**
   When you combine data from two tables (a "join"), if one side of that join has multiple rows for a single item on the other side (e.g. one invoice can have many line items in `InvoiceLine`), adding up numbers *after* that join can accidentally count the same invoice's total more than once — inflating the real number without anything looking obviously wrong. I addressed this by explicitly telling the AI, in its instructions, to prefer using `Invoice.Total` (already correctly totaled) instead of re-adding up individual line items after a join. But this is just an instruction — the AI could still ignore or forget it. A more solid fix, which I didn't build, would be to double-check any total by comparing it against a second, simpler query computed a different way, and flagging a mismatch rather than trusting the first number blindly.
---

## 7b. Key Decisions

**1. Two LLM calls with strictly different jobs, to keep answers grounded.**
Call 1 (`nl_to_sql.py`) only interprets the question and writes SQL (or
declines). Call 2 (`synthesize.py`) only explains results, and is *only ever
shown the actual rows the database returned* — never the schema, never
general world knowledge. It cannot invent a fact it wasn't handed.

**2. Skip the LLM entirely for trivial single-value results.**
If a query returns one row with ≤2 columns (e.g. a `COUNT(*)`), we format it
directly in code rather than asking an LLM to restate it.
*Alternative considered:* always call the LLM for consistency — rejected
because routing a number the code already has correctly through an LLM adds
latency, cost, and a real (if small) risk the model mistypes or paraphrases
the number, for no benefit.

**3. Two independent layers of read-only safety.**
Layer one: `validator.py` parses SQL into a syntax tree (via `sqlglot`) and
rejects anything that isn't a single `SELECT` against known tables — checking
the actual parsed structure, not scanning the raw text for scary keywords
(which is trivially bypassed by comments or casing tricks). Layer two:
`db.py` opens the SQLite connection itself in read-only mode
(`file:...?mode=ro`), so even if the validator missed something, the
database physically refuses to write. Verified directly: a deliberate
`DELETE` through the read-only connection raised `OperationalError: attempt
to write a readonly database`.
*Alternative considered:* validation only — rejected as a single point of
failure; a parser bug or an accidentally-added code path that skips
validation would have no backstop.

**4. Always ask for clarification on ambiguous questions; never auto-assume.**
Initially considered letting the model pick a reasonable default (e.g.
defaulting "best customer" to "highest total spend") and stating the
assumption alongside the answer. Decided against this: a wrong guess
presented confidently is worse than one extra round-trip. Verified live —
"Who is our best customer?" consistently returns a clarifying question and
never executes a query.

**5. Made the LLM provider swappable, in direct response to hitting real
quota limits with two different providers on the same day.** Not planned
upfront — added after Gemini's unexplained zero-quota issue and, separately,
after Groq's daily cap was exhausted mid-debugging. `llm_client.py` now reads
`LLM_PROVIDER` (`groq` or `ollama`) and exposes the same `get_client()` /
`MODEL_NAME` interface regardless of which is active, so no other file needed
to change when switching.

**6. Chose Ollama (local) over Groq (hosted) as the default, despite Groq
producing higher-quality SQL per call.** This was a deliberate reversal
partway through the project. Groq's Llama 3.3 70B genuinely wrote better SQL
than the local 8B model — but its free tier's 100,000-tokens/day cap was
repeatedly exhausted during ordinary iterative development (not any single
expensive call, just the cumulative cost of running the eval harness
multiple times while debugging).


---

## 7c. Design Questions

**1. Top ways this system could produce a wrong-but-confident answer, and how
to catch them:**

- **Hallucinated column/table names.** Observed directly: the model generated
  `T1.Name` on the `Customer` table, which only has `FirstName`/`LastName`.
  Caught because `executor.py` surfaces the raw SQLite error
  (`no such column`) rather than silently failing. This only works because
  the mistake happened to reference something that doesn't exist at all — a
  wrong-but-existing column (e.g. summing the wrong numeric field) would not
  be caught this way.
- **Join fan-out / double counting.** Joining through a one-to-many table
  (e.g. `InvoiceLine`) and summing at that grain can silently multiply a
  total. Mitigated with an explicit prompt instruction to prefer
  `Invoice.Total` for spend/revenue questions, but a prompt instruction is
  guidance, not a guarantee. A more robust catch would be a sanity-check pass
  (e.g. comparing an aggregate against a simpler, independently-computed
  baseline query) before returning the answer.
- **Right entity, missing the actual number asked for.** The "top spender"
  bug: correct customer identified via `ORDER BY`, but the aggregate value
  was never included in `SELECT`. Caught only because the eval harness
  specifically checks that a numeric value is present in the result rows,
  not just an identity string.

**2. If the dataset were much larger — too big to hand the whole schema to
the model, I would make this small change:** stop sending the full schema on every
call. Instead, add a retrieval step: given the question, first identify which
subset of tables are actually relevant (via lightweight keyword/embedding
search over table/column descriptions, or a cheap dedicated LLM call whose
only job is "which tables matter here"), and only include that subset's
schema text in the main SQL-generation prompt. This also directly addresses a
cost problem I experienced(sending the full 11-table schema on every
call was a meaningful fraction of the Groq daily token budget)

**Optional bonus — debugging "same question, two different answers":** this
happened for real, on `llama3.1:8b` via Ollama, before several of the
fixes above were in place — the same question returned an "ok" status with
an empty `sql` field once, and an incorrect "unanswerable" status on another
run. Debugging approach, in order: (1) confirm `temperature=0` is actually
being passed on every call, not just some of them — early in development it
wasn't being passed at all; (2) log and inspect the raw, unparsed tool-call
arguments from the provider, not just our parsed `QueryPlan` object, to
distinguish "the model is genuinely inconsistent" from "our parsing is
inconsistent"; (3) specifically check for malformed/incomplete tool calls
(missing required fields) rather than assuming the model's *reasoning*
differed — in our real case, the second run's tool call was simply missing
the `status` field, which our code now retries once for automatically.

---

## 7d. Code Critique

```python
def answer_question(question: str) -> str:
    schema = get_full_schema()                       # entire schema as text
    sql = llm(f"Schema: {schema}\nWrite SQL for: {question}")
    rows = db.execute(sql)                            # run whatever the model returns
    return llm(f"Answer '{question}' using this data: {rows}")
```

1. **No SQL validation before execution.** Whatever the LLM outputs runs
   immediately — no check it's a single `SELECT`, no check against
   statement-stacking (`SELECT 1; DROP TABLE Customer`), no restriction to
   known tables.`validator.py` exists specifically to close this gap,
   added these contstraints cause personally hit a hallucinated-column case.

2. **No read-only enforcement at the connection level.** `db.execute(sql)`
   gives no indication the underlying connection is read-only. If it's a
   normal read-write connection (the likely default), a destructive query —
   hallucinated or otherwise — would actually succeed. Two
   independent layers are used against this (validator + a connection opened in
   `mode=ro`); this snippet has none.

3. **No handling of ambiguous or unanswerable questions.** The function
   always attempts an answer. Given "Who is our best customer?" it would
   silently pick some interpretation and return a confident-sounding number.

4. **No row limit.** A query returning an enormous result set would be
   pulled into memory in full and then stuffed into a second LLM call,
   risking memory issues, a token-limit-exceeded/cost blowup, or outright
   failure. The validator auto-injects a `LIMIT` when the model's SQL omits
   one.

5. **The final answer isn't actually constrained to the real data.** Passing
   `rows` into the prompt doesn't stop the LLM from answering from general
   knowledge instead, especially given sparse or unusual-looking results.
   There's no explicit instruction restricting it to only state what's in
   `rows`. The synthesis prompt explicitly forbids adding outside facts.

---

## How "correct" is decided in the eval harness

For ambiguous/unanswerable questions, correct means the pipeline's status
matches exactly (`ambiguous`/`unanswerable`) — we don't grade the wording of
the clarifying question or refusal reason, just whether the system correctly
recognized the question needed one of those responses instead of a guess.

For answerable questions, correct means the expected value(s) — computed
independently, directly from the database, before any LLM was involved —
appear somewhere in the actual returned rows, within a small numeric
tolerance for aggregates (to allow for harmless floating-point rounding
differences, not real errors). This is a "does the evidence contain the
right answer" check via substring/tolerance matching, not an exact match on
the LLM's final prose wording, which is allowed to vary in phrasing as long
as the underlying data is right.

This approach is a practical heuristic, not a fully rigorous grader — see the
AI usage log above for a concrete case where it produced a false negative
(a correct percentage-form answer marked wrong because the benchmark only
expected the fraction form).

---

