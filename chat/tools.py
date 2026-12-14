"""The tools the assistant can call, as Claude sees them and as Python runs them.

Every tool returns a DataFrame. The model gets it back as CSV; the caller
keeps the DataFrame, so the dashboard can draw it and the evaluation can
compare it with a reference answer.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd

from analysis import DIMENSIONS, DIRECTORATES, NATURES, anomalies, forecast, load, variance
from chat.sql_guard import check

_FILTERS = {
    "directorate": {"type": "string", "enum": list(DIRECTORATES)},
    "nature": {"type": "string", "enum": list(NATURES)},
    "month_from": {"type": "integer", "description": "First month, 1 to 12."},
    "month_to": {"type": "integer", "description": "Last month, 1 to 12."},
}


def _schema(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


TOOLS = [
    {
        "name": "run_sql",
        "description": "Run one read-only DuckDB SELECT on fact_budget and get the rows back as CSV. "
                       "Use it for totals, filters and comparisons the other tools do not cover.",
        "input_schema": _schema({
            "sql": {"type": "string", "description": "A single SELECT on fact_budget."},
            "purpose": {"type": "string", "description": "One line on what this query answers."},
        }, ["sql", "purpose"]),
    },
    {
        "name": "variance_drivers",
        "description": "Split actual minus budget across one dimension and rank the items by how much of the "
                       "variance they explain (largest absolute first). Use it for 'why did we go over', "
                       "'who explains the overrun', 'what drove the variance'.",
        "input_schema": _schema({
            "by": {"type": "string", "enum": list(DIMENSIONS)},
            "top": {"type": "integer", "description": "How many items to return, 1 to 30. Default 10."},
            **_FILTERS,
        }, ["by"]),
    },
    {
        "name": "forecast_year_end",
        "description": "Forecast the 2025 year-end as if the books were closed at the end of month as_of. "
                       "Returns the plan method (spend so far + remaining budget) and the run-rate method "
                       "(remaining budget scaled by the last three months' actual/budget ratio). "
                       "Use it for 'where will we land', 'fechamento do ano', 'projeção'.",
        "input_schema": _schema({
            "as_of": {"type": "integer", "description": "Last closed month, 1 to 11 (9 = September)."},
            "by": {"type": "string", "enum": ["directorate", "cost_centre", "nature", "supplier"]},
            "directorate": _FILTERS["directorate"],
            "nature": _FILTERS["nature"],
        }, ["as_of", "by"]),
    },
    {
        "name": "find_anomalies",
        "description": "Scan every line (cost centre x supplier) for months where actuals broke from plan: "
                       "one-off spikes and lasting level shifts. Returns one row per event with the months, "
                       "the change in actual/budget and the money involved. Use it for 'anything unusual', "
                       "'what should I look at', 'anomalias'.",
        "input_schema": _schema({}, []),
    },
    {
        "name": "make_chart",
        "description": "Draw a chart for the user from a SELECT on fact_budget. Use it when a trend over months, "
                       "a ranking or a comparison is easier to see than to read. The user sees the chart next "
                       "to your answer; you get back the rows it was drawn from.",
        "input_schema": _schema({
            "sql": {"type": "string", "description": "A single SELECT whose columns include x and y."},
            "kind": {"type": "string", "enum": ["bar", "line", "barh"]},
            "x": {"type": "string", "description": "Column for the x axis (the categories for barh)."},
            "y": {"type": "array", "items": {"type": "string"}, "description": "One to three numeric columns."},
            "title": {"type": "string"},
        }, ["sql", "kind", "x", "y", "title"]),
    },
]
# Strict mode makes the arguments always match the schema. It does not take numeric ranges or array
# lengths, so those are in the descriptions and checked in Python, where a bad value becomes an error
# message the model can act on.
for tool in TOOLS:
    tool["strict"] = True


@dataclass
class Chart:
    kind: str
    x: str
    y: list[str]
    title: str
    data: pd.DataFrame


class ToolError(ValueError):
    pass


class Toolbox:
    """Runs the tools against one warehouse file."""

    def __init__(self, db: Path):
        self.db = db
        self._fact: pd.DataFrame | None = None

    @property
    def fact(self) -> pd.DataFrame:
        if self._fact is None:
            self._fact = load(self.db)
        return self._fact

    def sql(self, query: str) -> tuple[str, pd.DataFrame]:
        safe = check(query)
        with duckdb.connect(str(self.db), read_only=True) as con:
            return safe, con.execute(safe).df()

    def run(self, name: str, args: dict) -> tuple[pd.DataFrame, str | None, Chart | None]:
        """Return (result, the SQL that ran if any, a chart if one was drawn)."""
        try:
            if name == "run_sql":
                safe, df = self.sql(args["sql"])
                return df, safe, None
            if name == "variance_drivers":
                if not 1 <= args.get("top", 10) <= 30:
                    raise ToolError("top goes from 1 to 30")
                return variance.drivers(self.fact, **args), None, None
            if name == "forecast_year_end":
                return forecast.year_end(self.fact, **args), None, None
            if name == "find_anomalies":
                return anomalies.detect(self.fact), None, None
            if name == "make_chart":
                if not 1 <= len(args["y"]) <= 3:
                    raise ToolError("y takes one to three columns")
                safe, df = self.sql(args["sql"])
                missing = [c for c in [args["x"], *args["y"]] if c not in df.columns]
                if missing:
                    raise ToolError(f"columns {missing} are not in the query result {list(df.columns)}")
                if df.empty:
                    raise ToolError("the query returned no rows, so there is nothing to draw")
                chart = Chart(args["kind"], args["x"], list(args["y"]), args["title"], df)
                return df, safe, chart
        except (KeyError, TypeError) as exc:
            raise ToolError(f"bad arguments for {name}: {exc}") from exc
        raise ToolError(f"unknown tool '{name}'")
