# Talk to Your Data

A small service that lets you ask natural-language questions about the Chinook
music store database and get back a grounded, evidence-backed answer — not a
guess.

Ask a question, get back:
1. A plain-English answer
2. The exact SQL query that was run
3. The raw rows that query returned

If a question is ambiguous, it asks for clarification instead of guessing. If
the data simply doesn't support the question, it says so instead of inventing
an answer.

---

## Architecture, in short

```
question
  -> [1] LLM interprets the question -> SQL, or "ambiguous", or "unanswerable"
  -> [2] SQL is validated (read-only, single statement, known tables only)
  -> [3] SQL is executed against a read-only database connection
  -> [4] LLM explains the real result rows in plain English
         (skipped for trivial single-value results -- formatted directly instead)
```

Every step is a separate, independently-testable module under `app/`:

| File | Responsibility |
|---|---|
| `app/db.py` | Opens the database in a read-only connection |
| `app/schema.py` | Reads the live schema + sample rows, builds text for the LLM |
| `app/nl_to_sql.py` | LLM call #1: question -> SQL / ambiguous / unanswerable |
| `app/validator.py` | Validates SQL is safe before anything runs it |
| `app/executor.py` | Runs validated SQL, returns rows |
| `app/synthesize.py` | LLM call #2 (conditional): rows -> natural language |
| `app/pipeline.py` | Wires the above into one `answer_question()` function |
| `app/cli.py` | The command-line entry point (REPL or one-shot) |
| `app/llm_client.py` | Shared LLM client, switchable between Groq and Ollama |

---

## Setup

**Requirements:** Python 3.10+, git.

```bash
git clone <this-repo>
cd talk-to-your-data

python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

pip install -r requirements.txt
```

### Get the data

```bash
mkdir -p data
curl -L -o data/chinook.db "https://raw.githubusercontent.com/lerocha/chinook-database/master/ChinookDatabase/DataSources/Chinook_Sqlite.sqlite"
```

### Set up an LLM provider

This project supports two interchangeable providers (switch via the
`LLM_PROVIDER` env var). Both speak the same OpenAI-compatible API, so no
code changes are needed to switch. **Ollama is the default.**

**Option A — Ollama (local, free, no quota — default)**

1. Install Ollama: `curl -fsSL https://ollama.com/install.sh | sh`
2. Pull a model: `ollama pull llama3.1`
3. Make sure it's running: `curl http://localhost:11434` should respond.
4. That's it — no env var needed, this is the default.

We chose this as the default after Groq's free tier (below) proved
unreliable for repeated/sustained use: its daily token cap was repeatedly
exhausted during normal development, causing runs to fail through no fault
of the code itself. Ollama is slower per call (CPU-bound local inference)
and occasionally needs a retry on malformed tool calls (handled
automatically, see `nl_to_sql.py`), but it completes runs predictably every
time with no external dependency. See `WRITTEN.md` for the full story.

**Option B — Groq (hosted, faster, higher quality, free tier with caveats)**

1. Get a free key at https://console.groq.com/keys (no credit card required).
2. Create a `.env` file in the project root:
   ```
   GROQ_API_KEY=your-key-here
   ```
3. Run with `LLM_PROVIDER=groq` set.

Note: Groq's free tier has a daily token cap (100,000 tokens/day at time of
writing) that a single day of iterative development/eval runs can exhaust.
If you hit a `429` error mentioning "tokens per day", either wait (it's a
rolling 24h window) or switch back to Ollama (the default) instead.

### Verify the setup

```bash
python3 verify_setup.py
```

Should print 6 `PASS` lines confirming the database, safety checks, and
executor all work — no LLM/API key needed for this check.

---

## Running it

**Interactive REPL:**
```bash
python3 -m app.cli
```

**One-shot:**
```bash
python3 -m app.cli "How many customers are there?"
```

**Using Groq instead (requires GROQ_API_KEY, see setup above):**
```bash
LLM_PROVIDER=groq python3 -m app.cli
```

Example session:
```
> How many customers are there?
Answer: Result — COUNT(CustomerId): 59
--- evidence ---
SQL: SELECT COUNT(CustomerId) FROM Customer LIMIT 1000
Rows returned: 1
  {'COUNT(CustomerId)': 59}

> Who is our best customer?
That's ambiguous — What do you mean by 'best customer'? Do you want the
customer who has spent the most money, made the most purchases, or something
else?

> What is the profit margin on each album?
I can't answer that from this data: The schema does not contain the cost of
producing each album, which is necessary to calculate the profit margin.
```

---

## Running the evaluation harness

Runs 15 labeled benchmark questions (in `eval/benchmark.json`) through the
real pipeline and prints a pass/fail score.

```bash
python3 -m eval.run_eval
# or, using Groq (needs GROQ_API_KEY and a delay to respect rate limits):
LLM_PROVIDER=groq EVAL_DELAY_SECONDS=15 python3 -m eval.run_eval
```

To see the full evidence (SQL + rows + answer) for every question, not just
pass/fail, for manual review:

```bash
python3 -m eval.inspect_answers
```
This also saves everything to `eval/last_run_output.txt`.

**How "correct" is decided:** for ambiguous/unanswerable questions, correct
means the pipeline's status matches exactly (`ambiguous`/`unanswerable`). For
answerable questions, correct means the expected value(s) — computed
independently, straight from the database, before any LLM was involved —
appear in the actual returned rows, within a small numeric tolerance for
aggregates. This is a "does the evidence contain the right answer" check, not
an exact match on the LLM's prose wording, which is allowed to vary.

**Latest result:** 15/15 (see `eval/last_run_output.txt` for full evidence).

---

## Known limitations

- The local (Ollama) model is noticeably slower than Groq and was observed to
  occasionally produce malformed tool calls (missing required fields); we
  added a single retry for this specific case, but it's not foolproof.
- The eval harness's correctness checker is a heuristic (substring/tolerance
  matching), not a rigorous grader — see `WRITTEN.md` §7a for a concrete case
  where it produced a false negative.
- No retry-with-error-feedback loop on SQL execution failure (if the model's
  SQL fails to execute, we surface the error rather than automatically
  retrying with the error as context). This is a reasonable next step if
  execution-failure rate turns out to matter at larger scale.
