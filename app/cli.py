import sys

from app.pipeline import answer_question, PipelineResult

def print_result(result: PipelineResult) -> None:
    print()
    if result.status == "ok":
        print(f"Answer: {result.answer}")
        print()
        print("--- evidence ---")
        print(f"SQL: {result.sql}")
        print(f"Rows returned are : {len(result.rows)}")
        for row in result.rows[:10]:
            print(f"  {row}")
        if len(result.rows) > 10:
            print(f"  ... and {len(result.rows) - 10} more row(s)")

    elif result.status == "ambiguous":
        print(f"That's ambiguous — {result.clarifying_question}")

    elif result.status == "unanswerable":
        print(f"I can't answer that from this data: {result.reason}")

    else:  # "error"
        print(f"Something went wrong: {result.reason}")
        if result.sql:
            print(f"(SQL attempted: {result.sql})")
    print()


def run_repl() -> None:
    print("Hey you can talk to me! Ask a question about the Chinook music store database.")
    print("Type 'exit' or 'quit' to stop.\n")
    while True:
        try:
            question = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break

        if not question:
            continue
        if question.lower() in ("exit", "quit"):
            print("Exiting.")
            break

        result = answer_question(question)
        print_result(result)


def run_one_shot(question: str) -> None:
    result = answer_question(question)
    print_result(result)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        run_one_shot(" ".join(sys.argv[1:]))
    else:
        run_repl()


#python3 -m app.cli                  # interactive REPL, you can ask multiple questions
#python3 -m app.cli "your question"  # answer one question and exit
