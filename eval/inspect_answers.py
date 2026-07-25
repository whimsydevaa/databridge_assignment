"""
Runs every benchmark question and prints/saves the FULL evidence (status,
SQL, rows, answer) for manual review -- not just pass/fail. This is what a
human skim of "are these answers actually right" looks like, and the saved
output doubles as the committed eval harness output for the assignment
deliverables.

Run with:
    python3 -m eval.inspect_answers
    LLM_PROVIDER=ollama python3 -m eval.inspect_answers

Writes eval/last_run_output.txt in addition to printing to screen.
"""

import json
import os
import sys
import time
from pathlib import Path

from app.pipeline import answer_question

BENCHMARK_PATH = Path(__file__).parent / "benchmark.json"
OUTPUT_PATH = Path(__file__).parent / "last_run_output.txt"

DELAY_SECONDS = float(os.environ.get("EVAL_DELAY_SECONDS", "0"))


def main():
    items = json.loads(BENCHMARK_PATH.read_text())
    lines = []

    for item in items:
        question = item["question"]
        header = f"\n{'='*70}\n[{item['id']}] {question}\nexpected_type: {item['expected_type']}"
        print(header, file=sys.stderr)
        lines.append(header)

        try:
            r = answer_question(question)
        except Exception as e:
            block = f"EXCEPTION: {e}"
            print(block, file=sys.stderr)
            lines.append(block)
            time.sleep(DELAY_SECONDS)
            continue

        block_lines = [f"status: {r.status}"]
        if r.status == "ok":
            block_lines.append(f"sql: {r.sql}")
            block_lines.append(f"rows: {r.rows}")
            block_lines.append(f"answer: {r.answer}")
        elif r.status == "ambiguous":
            block_lines.append(f"clarifying_question: {r.clarifying_question}")
        elif r.status == "unanswerable":
            block_lines.append(f"reason: {r.reason}")
        else:
            block_lines.append(f"reason: {r.reason}")
            block_lines.append(f"sql: {r.sql}")

        block = "\n".join(block_lines)
        print(block, file=sys.stderr)
        lines.append(block)
        time.sleep(DELAY_SECONDS)

    OUTPUT_PATH.write_text("\n".join(lines))
    print(f"\n\nFull output saved to {OUTPUT_PATH}", file=sys.stderr)


if __name__ == "__main__":
    main()
