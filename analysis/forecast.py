"""Year-end forecast from a month-end close, and how good it would have been.

Two methods, both standard in FP&A:

* plan: what has been spent so far plus the budget still to come. Assumes the
  rest of the year goes to plan.
* run-rate: what has been spent so far plus the remaining budget scaled by how
  far actuals ran from budget in the last three closed months. Picks up a
  change in level (a migration, new hires) as soon as it shows.

`backtest` closes every month from March to November in turn, forecasts the
year at each line (cost centre x supplier) and compares with what the year
actually came to. The data covers the whole year, so the answer is known.
"""
from __future__ import annotations

import pandas as pd

from analysis import DIMENSIONS, filtered

LINE = ["cost_centre", "supplier"]


def _line_forecast(df: pd.DataFrame, as_of: int, window: int = 3) -> pd.DataFrame:
    month = df["month"].dt.month
    closed, open_ = df[month <= as_of], df[month > as_of]
    recent = closed[closed["month"].dt.month > as_of - window]
    keys = LINE + ["directorate", "nature"]
    out = closed.groupby(keys)[["budget_brl", "actual_brl"]].sum().add_prefix("ytd_")
    out["remaining_budget_brl"] = open_.groupby(keys)["budget_brl"].sum()
    out["remaining_budget_brl"] = out["remaining_budget_brl"].fillna(0)
    rr = recent.groupby(keys)[["budget_brl", "actual_brl"]].sum()
    out["run_rate_ratio"] = rr["actual_brl"] / rr["budget_brl"]
    out["plan_forecast_brl"] = out["ytd_actual_brl"] + out["remaining_budget_brl"]
    out["run_rate_forecast_brl"] = out["ytd_actual_brl"] + out["remaining_budget_brl"] * out["run_rate_ratio"]
    out["full_year_budget_brl"] = out["ytd_budget_brl"] + out["remaining_budget_brl"]
    return out.reset_index()


def year_end(df: pd.DataFrame, as_of: int = 9, by: str = "directorate",
             directorate: str | None = None, nature: str | None = None) -> pd.DataFrame:
    """Forecast the 2025 total as if the books were closed at the end of month `as_of`."""
    if not 1 <= as_of <= 11:
        raise ValueError("as_of is the last closed month, from 1 to 11")
    if by not in DIMENSIONS or by == "month":
        raise ValueError(f"cannot group a year-end forecast by '{by}'")
    lines = _line_forecast(filtered(df, directorate=directorate, nature=nature), as_of)
    cols = ["full_year_budget_brl", "ytd_actual_brl", "plan_forecast_brl", "run_rate_forecast_brl"]
    out = lines.groupby(by)[cols].sum().reset_index()
    out["run_rate_vs_budget_brl"] = out["run_rate_forecast_brl"] - out["full_year_budget_brl"]
    out["run_rate_vs_budget_pct"] = (out["run_rate_forecast_brl"] / out["full_year_budget_brl"] - 1) * 100
    out.insert(1, "closed_through_month", as_of)
    return out.sort_values("run_rate_vs_budget_brl", ascending=False).round(2).reset_index(drop=True)


def backtest(df: pd.DataFrame, months: range = range(3, 12)) -> pd.DataFrame:
    """Weighted absolute percentage error (WAPE) of both methods, line by line, per closing month."""
    truth = df.groupby(LINE)["actual_brl"].sum()
    rows = []
    for as_of in months:
        f = _line_forecast(df, as_of).set_index(LINE)
        actual = truth.loc[f.index]
        row = {"closed_through_month": as_of}
        for method in ("plan", "run_rate"):
            err = (f[f"{method}_forecast_brl"] - actual).abs().sum()
            row[f"{method}_wape_pct"] = err / actual.sum() * 100
        rows.append(row)
    return pd.DataFrame(rows).round(2)
