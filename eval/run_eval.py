"""Execution accuracy of the analyst on eval/questions.yaml.

Each item has a question (or a list of turns, for follow-ups) and one
reference: `gold` is a SQL query, `gold_tool` an analysis tool call, and
`expect: no_data` marks a question the table cannot answer. An answer is
right when the last result the assistant produced holds the reference
numbers (column names, extra columns and row order ignored, amounts to the
cent), or, for `no_data`, when it produced no rows to back a number.

    python -m eval.run_eval                     # needs Anthropic credentials; writes eval/results.json
    python -m eval.run_eval --gold-only         # checks the references run, no API calls
    python -m eval.run_eval --only 3 7          # a few items
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import pandas as pd
import yaml

from chat.assistant import DB, MODEL, Session, run_query
from chat.tools import Toolbox

QUESTIONS = Path(__file__).with_name("questions.yaml")
RESULTS = Path(__file__).with_name("results.json")


def column_values(series: pd.Series) -> list:
    return sorted((round(float(v), 2) if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)
                   for v in series), key=str)


def same_result(got: pd.DataFrame | None, want: pd.DataFrame) -> bool:
    """Right if the rows match and every reference column appears in the answer.

    Extra columns in the assistant's result (for example the budget next to the
    variance) do not make it wrong; a missing or different number does.
    """
    if got is None or len(got) != len(want):
        return False
    available = [column_values(got[c]) for c in got.columns]
    return all(column_values(want[c]) in available for c in want.columns)


def no_data(got: pd.DataFrame | None) -> bool:
    return got is None or got.empty or bool(got.isna().all().all())


def reference(item: dict, toolbox: Toolbox) -> pd.DataFrame | None:
    if "gold" in item:
        return run_query(item["gold"])
    if "gold_tool" in item:
        df, _, _ = toolbox.run(item["gold_tool"]["name"], item["gold_tool"]["args"])
        return df[item["gold_tool"]["columns"]]
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gold-only", action="store_true")
    parser.add_argument("--only", type=int, nargs="*")
    args = parser.parse_args()
    items = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    toolbox = Toolbox(DB)
    records, right = [], 0
    for i, item in enumerate(items, start=1):
        if args.only and i not in args.only:
            continue
        turns = item.get("turns") or [item["question"]]
        want = reference(item, toolbox)
        if args.gold_only:
            print(f"{i:>2}. ok  {turns[-1]}  -> {'no data' if want is None else f'{len(want)} row(s)'}")
            continue
        session, started = Session(), time.time()
        for turn in turns:
            answer = session.ask(turn)
        ok = no_data(answer.last_result) if item.get("expect") == "no_data" else same_result(answer.last_result, want)
        right += ok
        records.append({"id": i, "category": item.get("category", "sql"), "turns": turns, "right": bool(ok),
                        "answer": answer.text, "tools": [s.tool for s in answer.steps],
                        "errors_fixed": sum(not s.ok for s in answer.steps),
                        "seconds": round(time.time() - started, 1),
                        "input_tokens": answer.usage.input_tokens, "output_tokens": answer.usage.output_tokens,
                        "cache_read_tokens": answer.usage.cache_read_tokens,
                        "cost_usd": answer.usage.cost_usd(session.model)})
        print(f"{i:>2}. {'right' if ok else 'WRONG'}  {turns[-1]}\n    {answer.text}\n")
    if args.gold_only:
        return
    n = len(records)
    by_cat = pd.DataFrame(records).groupby("category")["right"].agg(["sum", "count"])
    summary = {"model": MODEL, "date": time.strftime("%Y-%m-%d"), "right": right, "total": n,
               "by_category": {c: f"{int(r['sum'])}/{int(r['count'])}" for c, r in by_cat.iterrows()},
               "median_seconds": float(pd.Series([r["seconds"] for r in records]).median()),
               "total_cost_usd": round(sum(r["cost_usd"] or 0 for r in records), 4)}
    RESULTS.write_text(json.dumps({"summary": summary, "items": records}, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    print(f"Execution accuracy: {right}/{n}  {summary['by_category']}  -> {RESULTS.name}")


if __name__ == "__main__":
    main()
