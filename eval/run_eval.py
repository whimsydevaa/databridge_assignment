import json
import os
import sys
import time
from pathlib import Path

from app.pipeline import answer_question

BENCHMARK_PATH = Path(__file__).parent / "benchmark.json"

# Ollama (the default provider, see llm_client.py) has no rate limit, so no
# delay is needed by default. If running against Groq (LLM_PROVIDER=groq),
# set EVAL_DELAY_SECONDS=15 or higher to stay under its per-minute cap.
DELAY_BETWEEN_QUESTIONS_SECONDS = float(os.environ.get("EVAL_DELAY_SECONDS", "0"))
MAX_RATE_LIMIT_RETRIES = 3
RATE_LIMIT_RETRY_WAIT_SECONDS = 20


def _flatten_row_values(rows: list[dict]) -> list:
    values = []
    for row in rows:
        values.extend(row.values())
    return values


def _numeric_match(expected: float, rows: list[dict], tolerance: float) -> bool:
    for value in _flatten_row_values(rows):
        try:
            if abs(float(value) - float(expected)) <= tolerance:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _string_match(expected: str, rows: list[dict]) -> bool:
    haystack = " ".join(str(v) for v in _flatten_row_values(rows)).lower()
    # For multi-word expected values (e.g. "Jane Peacock"), require every
    # word to appear somewhere in the row values -- handles names split
    # across FirstName/LastName columns.
    return all(word.lower() in haystack for word in expected.split())


def check_ok_question(item: dict, result) -> tuple[bool, str]:
    if result.status != "ok":
        return False, f"expected status=ok, got status={result.status} ({result.reason or result.clarifying_question})"

    checks_run = []

    if "expected_value" in item:
        expected = item["expected_value"]
        if isinstance(expected, (int, float)):
            tolerance = item.get("tolerance", 0.01)
            ok = _numeric_match(expected, result.rows, tolerance)
        else:
            ok = _string_match(str(expected), result.rows)
        checks_run.append(("expected_value", ok))

    if "accepted_values" in item:
        # Any one of several acceptable numeric forms counts as correct
        # (e.g. a ratio expressed as 0.305 or as 30.5% are both right).
        tolerance = item.get("tolerance", 0.01)
        ok = any(_numeric_match(v, result.rows, tolerance) for v in item["accepted_values"])
        checks_run.append(("accepted_values", ok))

    if "expected_top_value" in item:
        ok = _string_match(str(item["expected_top_value"]), result.rows)
        checks_run.append(("expected_top_value", ok))

    if "expected_top_numeric" in item:
        tolerance = item.get("tolerance", 0.5)  # aggregates can have small rounding drift
        ok = _numeric_match(item["expected_top_numeric"], result.rows, tolerance)
        checks_run.append(("expected_top_numeric", ok))

    if not checks_run:
        # No specific value to check -- status==ok is enough (shouldn't
        # happen given how benchmark.json is written, but don't crash).
        return True, "status ok (no value check specified)"

    all_ok = all(ok for _, ok in checks_run)
    detail = ", ".join(f"{name}={'pass' if ok else 'FAIL'}" for name, ok in checks_run)
    return all_ok, detail


def _answer_with_rate_limit_retry(question: str):
    """
    Calls answer_question, retrying on a 429 rate-limit error specifically
    (not on other exceptions -- those should surface as real failures).
    """
    last_error = None
    for attempt in range(1, MAX_RATE_LIMIT_RETRIES + 1):
        try:
            return answer_question(question)
        except Exception as e:
            error_str = str(e)
            if "per day" in error_str.lower() or "TPD" in error_str:
                # Daily cap -- a short retry wait is pointless, this needs
                # real time (often ~10+ minutes) to free up. Fail fast and
                # clearly rather than burning more quota on retries.
                raise RuntimeError(
                    f"Hit a DAILY token quota (not a per-minute one) -- retrying "
                    f"won't help for several minutes. Original error: {error_str}"
                )
            if "429" in error_str or "rate_limit" in error_str.lower() or "Connection error" in error_str:
                last_error = e
                print(f"    rate limited, waiting before retry ({attempt}/{MAX_RATE_LIMIT_RETRIES})...", file=sys.stderr)
                time.sleep(RATE_LIMIT_RETRY_WAIT_SECONDS)
                continue
            raise
    raise last_error


def run_benchmark():
    items = json.loads(BENCHMARK_PATH.read_text())

    results = []
    for item in items:
        question = item["question"]
        expected_type = item["expected_type"]
        print(f"[{item['id']:2d}] {question}", file=sys.stderr)

        try:
            result = _answer_with_rate_limit_retry(question)
        except Exception as e:
            results.append({
                "id": item["id"], "question": question, "passed": False,
                "detail": f"pipeline raised an exception: {e}",
            })
            time.sleep(DELAY_BETWEEN_QUESTIONS_SECONDS)
            continue

        if expected_type in ("ambiguous", "unanswerable"):
            passed = result.status == expected_type
            detail = "status matched" if passed else f"expected status={expected_type}, got status={result.status}"
        else:  # "ok"
            passed, detail = check_ok_question(item, result)

        results.append({
            "id": item["id"], "question": question, "passed": passed, "detail": detail,
        })
        time.sleep(DELAY_BETWEEN_QUESTIONS_SECONDS)

    return results


def print_summary(results):
    passed = [r for r in results if r["passed"]]
    failed = [r for r in results if not r["passed"]]

    print("\n" + "=" * 70)
    print(f"SCORE: {len(passed)}/{len(results)} ({100 * len(passed) / len(results):.0f}%)")
    print("=" * 70)

    if failed:
        print(f"\n{len(failed)} FAILED question(s):\n")
        for r in failed:
            print(f"  [{r['id']}] {r['question']}")
            print(f"       -> {r['detail']}")
    else:
        print("\nAll questions passed.")
    print()


if __name__ == "__main__":
    results = run_benchmark()
    print_summary(results)
