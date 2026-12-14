"""Finance analyses the assistant can call as tools, and the dashboard shows.

Each function reads the warehouse through a read-only DuckDB connection and
returns a DataFrame, so the same numbers reach the chatbot, the dashboard and
the tests.
"""
from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "warehouse" / "finance.duckdb"

DIMENSIONS = ("directorate", "cost_centre", "nature", "supplier", "month")
DIRECTORATES = ("Tecnologia", "Operações", "Atendimento")
NATURES = ("OPEX", "CAPEX", "PESSOAL")


def load(db: Path = DB) -> pd.DataFrame:
    """The whole fact table (204 rows here; a real one would be filtered in SQL)."""
    with duckdb.connect(str(db), read_only=True) as con:
        df = con.execute("SELECT * FROM fact_budget").df()
    df["month"] = pd.to_datetime(df["month"])
    df["cost_centre"] = df["cost_centre_code"] + " " + df["cost_centre"]
    return df


def filtered(df: pd.DataFrame, directorate: str | None = None, nature: str | None = None,
             month_from: int | None = None, month_to: int | None = None) -> pd.DataFrame:
    """Apply the filters every analysis accepts. Unknown values raise, so the model gets a clear error."""
    if directorate is not None:
        if directorate not in DIRECTORATES:
            raise ValueError(f"unknown directorate '{directorate}'; use one of {', '.join(DIRECTORATES)}")
        df = df[df["directorate"] == directorate]
    if nature is not None:
        if nature not in NATURES:
            raise ValueError(f"unknown nature '{nature}'; use one of {', '.join(NATURES)}")
        df = df[df["nature"] == nature]
    lo, hi = month_from or 1, month_to or 12
    if not 1 <= lo <= hi <= 12:
        raise ValueError("months go from 1 to 12, with month_from <= month_to")
    return df[df["month"].dt.month.between(lo, hi)]
