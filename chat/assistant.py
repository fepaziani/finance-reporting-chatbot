"""A finance chatbot that answers by querying the warehouse, never from memory.

Claude gets the schema and one tool, `run_sql`. Every query it writes goes
through `sql_guard.check` and runs on a read-only DuckDB connection; the rows
go back to the model, which answers in the language of the question. The
caller also gets every query that ran, so each number can be traced.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from chat.sql_guard import GuardError, check

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "warehouse" / "finance.duckdb"
MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
MAX_STEPS = 5
ROWS_TO_MODEL = 50

SYSTEM = """You are the finance assistant of an insurer's services unit. You answer questions
about the 2025 budget by querying the data warehouse. Never state a number that did not come
from a query result in this conversation.

Database: DuckDB, one table.

fact_budget (one row per month, cost centre and supplier)
  month             DATE     first day of the month, 2025-01-01 to 2025-12-01
  directorate       VARCHAR  'Tecnologia', 'Operações', 'Atendimento'
  cost_centre_code  VARCHAR  e.g. 'CC-110'
  cost_centre       VARCHAR  e.g. 'Infraestrutura'
  nature            VARCHAR  'OPEX', 'CAPEX' or 'PESSOAL' (payroll)
  supplier          VARCHAR  unified supplier name, e.g. 'Amazon Web Services'; payroll is 'Folha de pagamento'
  budget_brl        DOUBLE   budgeted amount in reais (orçado)
  actual_brl        DOUBLE   actual amount in reais (realizado)
  source_file       VARCHAR  file the row came from

Glossary: orçado = budget, realizado = actual, estouro = actual above budget,
variação = actual - budget, trimestre = quarter (Q1 = Jan-Mar).

Rules:
- Use run_sql for every figure. Aggregate in SQL; do not add numbers yourself.
- If a query fails, read the error and fix the query.
- Answer in the language of the question, in two to four sentences, with amounts in R$ and the period.
- If the data cannot answer the question, say so and say what the table does contain."""

TOOLS = [{
    "name": "run_sql",
    "description": "Run one read-only SELECT on the DuckDB warehouse and get the rows back as CSV.",
    "input_schema": {
        "type": "object",
        "properties": {
            "sql": {"type": "string", "description": "A single DuckDB SELECT on fact_budget."},
            "purpose": {"type": "string", "description": "One line on what this query answers."},
        },
        "required": ["sql"],
    },
}]


@dataclass
class Answer:
    text: str
    queries: list[str] = field(default_factory=list)
    last_result: pd.DataFrame | None = None


def run_query(sql: str, db: Path = DB) -> pd.DataFrame:
    safe = check(sql)
    with duckdb.connect(str(db), read_only=True) as con:
        return con.execute(safe).df()


def _tool_result(block, db: Path, answer: Answer) -> dict:
    sql = block.input.get("sql", "")
    try:
        df = run_query(sql, db)
    except (GuardError, duckdb.Error) as exc:
        return {"type": "tool_result", "tool_use_id": block.id, "is_error": True, "content": f"Error: {exc}"}
    answer.queries.append(check(sql))
    answer.last_result = df
    shown = df.head(ROWS_TO_MODEL).to_csv(index=False)
    note = f"\n({len(df)} rows; first {ROWS_TO_MODEL} shown)" if len(df) > ROWS_TO_MODEL else ""
    return {"type": "tool_result", "tool_use_id": block.id, "content": shown + note}


def ask(question: str, client=None, db: Path = DB, model: str = MODEL) -> Answer:
    if client is None:
        from anthropic import Anthropic
        client = Anthropic()
    answer = Answer(text="")
    messages = [{"role": "user", "content": question}]
    for _ in range(MAX_STEPS):
        response = client.messages.create(model=model, max_tokens=1024, system=SYSTEM,
                                          tools=TOOLS, messages=messages)
        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason != "tool_use":
            answer.text = "".join(b.text for b in response.content if b.type == "text").strip()
            return answer
        results = [_tool_result(b, db, answer) for b in response.content if b.type == "tool_use"]
        messages.append({"role": "user", "content": results})
    answer.text = "I could not finish within the step limit; the queries I ran are listed below."
    return answer
