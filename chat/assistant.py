"""A finance analyst agent that answers by running tools on the warehouse, never from memory.

Claude gets the schema, a glossary and five tools: SQL, variance drivers, a
year-end forecast, an anomaly scan and charts. Every SQL it writes goes
through `sql_guard.check` and runs on a read-only DuckDB connection. A tool
error goes back to the model, which fixes its call and tries again.

`Session` keeps the conversation, so follow-up questions ("and in Q4?") work.
Every answer carries the steps that produced it, the charts and the token
usage, so each number can be traced and each answer priced.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from chat.sql_guard import GuardError, check
from chat.tools import TOOLS, Chart, Toolbox, ToolError

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "warehouse" / "finance.duckdb"
MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
EFFORT = os.getenv("ANTHROPIC_EFFORT", "medium")
MAX_STEPS = 8
ROWS_TO_MODEL = 50
# USD per million tokens: input, output, cache write, cache read. Only used to show what an answer cost.
PRICES = {"claude-opus-5-5": (4.0, 20.0, 5.0, 0.20), "claude-sonnet-5-5": (2.0, 10.0, 2.5, 0.10),
          "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01)}

SYSTEM = """You are the FP&A analyst of an insurer's services unit. You answer questions about the
2025 budget with the tools you have. Never state a number that did not come from a tool result in this
conversation.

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

Glossary: orçado = budget, realizado = actual, estouro = actual above budget, variação = actual - budget,
trimestre = quarter (Q1 = Jan-Mar), semestre = half-year, fechamento/projeção = year-end forecast.

How to work:
- Pick the tool that fits: variance_drivers for why a variance happened, forecast_year_end for where the
  year will land, find_anomalies for what looks unusual, run_sql for everything else. Aggregate in the
  tool; do not add numbers up yourself.
- Call make_chart when the answer is a trend over months or a ranking of more than three items.
- If a tool returns an error, read it and fix the call.
- Answer in the language of the question. Lead with the answer in one sentence, then two or three
  sentences of support with amounts in R$ and the period. When you used a forecast, say which method and
  as of which month.
- If the data cannot answer the question (another year, a field the table does not have), say so and say
  what the table does contain."""


@dataclass
class Step:
    tool: str
    input: dict
    ok: bool
    sql: str | None = None
    rows: int = 0
    error: str | None = None


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0

    def add(self, u) -> None:
        self.input_tokens += u.input_tokens or 0
        self.output_tokens += u.output_tokens or 0
        self.cache_write_tokens += getattr(u, "cache_creation_input_tokens", 0) or 0
        self.cache_read_tokens += getattr(u, "cache_read_input_tokens", 0) or 0

    def cost_usd(self, model: str) -> float | None:
        if model not in PRICES:
            return None
        p = PRICES[model]
        return (self.input_tokens * p[0] + self.output_tokens * p[1]
                + self.cache_write_tokens * p[2] + self.cache_read_tokens * p[3]) / 1e6


@dataclass
class Answer:
    text: str
    steps: list[Step] = field(default_factory=list)
    charts: list[Chart] = field(default_factory=list)
    last_result: pd.DataFrame | None = None
    usage: Usage = field(default_factory=Usage)

    @property
    def queries(self) -> list[str]:
        return [s.sql for s in self.steps if s.ok and s.sql]


def run_query(sql: str, db: Path = DB) -> pd.DataFrame:
    safe = check(sql)
    with duckdb.connect(str(db), read_only=True) as con:
        return con.execute(safe).df()


def _text(content) -> str:
    return "".join(b.text for b in content if b.type == "text").strip()


class Session:
    """One conversation with the analyst. Call `ask` once per user question."""

    def __init__(self, client=None, db: Path = DB, model: str = MODEL, effort: str = EFFORT):
        if client is None:
            from anthropic import Anthropic
            client = Anthropic()
        self.client, self.model, self.effort = client, model, effort
        self.toolbox = Toolbox(db)
        self.messages: list[dict] = []

    def _create(self):
        return self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=[{"type": "text", "text": SYSTEM}],
            tools=TOOLS,
            messages=self.messages,
            output_config={"effort": self.effort},
            cache_control={"type": "ephemeral"},   # the system prompt, tools and history are cached between turns
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",                   # if the model declines, the API retries on a fallback model
        )

    def _run_tool(self, block, answer: Answer) -> dict:
        args = dict(block.input or {})
        try:
            df, sql, chart = self.toolbox.run(block.name, args)
        except (GuardError, ToolError, ValueError, duckdb.Error) as exc:
            answer.steps.append(Step(block.name, args, ok=False, error=str(exc)))
            return {"type": "tool_result", "tool_use_id": block.id, "is_error": True, "content": f"Error: {exc}"}
        answer.steps.append(Step(block.name, args, ok=True, sql=sql, rows=len(df)))
        answer.last_result = df
        if chart is not None:
            answer.charts.append(chart)
        shown = df.head(ROWS_TO_MODEL).to_csv(index=False)
        note = f"\n({len(df)} rows; first {ROWS_TO_MODEL} shown)" if len(df) > ROWS_TO_MODEL else ""
        if chart is not None:
            note += "\n(The chart is shown to the user.)"
        return {"type": "tool_result", "tool_use_id": block.id, "content": shown + note}

    def ask(self, question: str) -> Answer:
        answer = Answer(text="")
        self.messages.append({"role": "user", "content": question})
        for _ in range(MAX_STEPS):
            response = self._create()
            if response.usage is not None:
                answer.usage.add(response.usage)
            # Keep the whole content (thinking blocks included): the next request must carry it unchanged.
            self.messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "refusal":
                answer.text = "The model declined to answer this question."
                return answer
            if response.stop_reason != "tool_use":
                answer.text = _text(response.content)
                return answer
            results = [self._run_tool(b, answer) for b in response.content if b.type == "tool_use"]
            self.messages.append({"role": "user", "content": results})
        answer.text = "I could not finish within the step limit; the steps I ran are listed below."
        # Close the open tool loop so the next question starts from a valid conversation.
        self.messages.append({"role": "assistant", "content": answer.text})
        return answer


def ask(question: str, client=None, db: Path = DB, model: str = MODEL) -> Answer:
    """One question, no follow-ups."""
    return Session(client=client, db=db, model=model).ask(question)
