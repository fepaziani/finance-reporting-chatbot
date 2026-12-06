"""Ask the finance assistant a question.

    python -m chat "Qual diretoria mais estourou o orçamento em 2025?"
    python -m chat            # interactive
"""
import sys

from chat.assistant import ask


def show(question: str) -> None:
    answer = ask(question)
    print(answer.text)
    for sql in answer.queries:
        print(f"\n  SQL: {sql}")
    print()


def main() -> None:
    if len(sys.argv) > 1:
        show(" ".join(sys.argv[1:]))
        return
    print("Ask about the 2025 budget (empty line to quit).")
    while (question := input("> ").strip()):
        show(question)


if __name__ == "__main__":
    main()
