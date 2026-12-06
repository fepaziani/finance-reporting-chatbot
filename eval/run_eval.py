"""Execution accuracy of the assistant on eval/questions.yaml.

A question counts as right when the last query the assistant ran returns the
same numbers as the reference query (column names and row order ignored,
amounts compared to the cent).

    python -m eval.run_eval              # needs ANTHROPIC_API_KEY
    python -m eval.run_eval --gold-only  # just checks the reference queries run
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
import yaml

from chat.assistant import ask, run_query

QUESTIONS = Path(__file__).with_name("questions.yaml")


def column_values(series: pd.Series) -> list:
    return sorted((round(v, 2) if isinstance(v, float) else str(v) for v in series), key=str)


def same_result(got: pd.DataFrame | None, want: pd.DataFrame) -> bool:
    """Right if the rows match and every reference column appears in the answer.

    Extra columns in the assistant's query (for example the budget next to the
    variance) do not make it wrong; a missing or different number does.
    """
    if got is None or len(got) != len(want):
        return False
    available = [column_values(got[c]) for c in got.columns]
    return all(column_values(want[c]) in available for c in want.columns)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gold-only", action="store_true")
    args = parser.parse_args()
    items = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    right = 0
    for i, item in enumerate(items, start=1):
        want = run_query(item["gold"])
        if args.gold_only:
            print(f"{i:>2}. ok  {item['question']}  -> {len(want)} row(s)")
            continue
        answer = ask(item["question"])
        ok = same_result(answer.last_result, want)
        right += ok
        print(f"{i:>2}. {'right' if ok else 'WRONG'}  {item['question']}\n    {answer.text}\n")
    if not args.gold_only:
        print(f"Execution accuracy: {right}/{len(items)}")


if __name__ == "__main__":
    main()
