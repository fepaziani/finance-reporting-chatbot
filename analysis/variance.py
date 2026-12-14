"""Where a budget variance comes from.

`drivers` splits the total variance (actual - budget) across one dimension and
says how much of it each item explains. `bridge` turns that into the steps of a
waterfall: budget, the largest drivers one by one, everything else, actual.
"""
from __future__ import annotations

import pandas as pd

from analysis import DIMENSIONS, filtered


def drivers(df: pd.DataFrame, by: str = "supplier", top: int = 10, **filters) -> pd.DataFrame:
    if by not in DIMENSIONS:
        raise ValueError(f"cannot group by '{by}'; use one of {', '.join(DIMENSIONS)}")
    data = filtered(df, **filters)
    if data.empty:
        raise ValueError("no rows match these filters")
    key = data["month"].dt.strftime("%Y-%m") if by == "month" else data[by]
    out = (data.groupby(key)[["budget_brl", "actual_brl"]].sum()
           .rename_axis(by).reset_index())
    out["variance_brl"] = out["actual_brl"] - out["budget_brl"]
    out["variance_pct"] = (out["actual_brl"] / out["budget_brl"] - 1) * 100
    total = out["variance_brl"].sum()
    # Share of the net variance; items moving against it get a negative share.
    out["share_of_net_variance_pct"] = out["variance_brl"] / total * 100 if total else 0.0
    out = out.reindex(out["variance_brl"].abs().sort_values(ascending=False).index)
    return out.head(top).reset_index(drop=True).round(2)


def bridge(df: pd.DataFrame, by: str = "supplier", top: int = 5, **filters) -> pd.DataFrame:
    """Budget -> top drivers -> others -> actual, ready for a waterfall chart."""
    data = filtered(df, **filters)
    every = drivers(df, by=by, top=10_000, **filters)
    head = every.head(top)
    others = every["variance_brl"].iloc[top:].sum()
    steps = [("Budget", data["budget_brl"].sum(), "total")]
    steps += [(str(r[by]), r["variance_brl"], "relative") for _, r in head.iterrows()]
    steps += [("Others", others, "relative"), ("Actual", data["actual_brl"].sum(), "total")]
    return pd.DataFrame(steps, columns=["step", "value_brl", "kind"]).round(2)
