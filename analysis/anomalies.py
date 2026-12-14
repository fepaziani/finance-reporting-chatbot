"""Find the months and lines where spending broke from plan, without being told where to look.

Two detectors over the ratio actual / budget of every line (cost centre x supplier):

* spike: a month whose ratio sits far outside the normal noise of the whole
  table, measured with a robust z-score (median and MAD, so the anomalies
  themselves do not widen the band they are judged against);
* level shift: a line whose ratio steps up or down at some month and stays
  there, found by trying every split point and keeping the one that best
  separates before from after. This catches changes too small to trip the
  spike detector month by month, such as payroll running 12% over from May.

Consecutive flagged months of a line are merged into one event.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LINE = ["cost_centre", "supplier"]


def _ratios(df: pd.DataFrame) -> pd.DataFrame:
    out = df.groupby(LINE + ["directorate", "month"])[["budget_brl", "actual_brl"]].sum().reset_index()
    out["ratio"] = out["actual_brl"] / out["budget_brl"]
    out["m"] = out["month"].dt.month
    return out


def _runs(months: list[int]) -> list[tuple[int, int]]:
    runs, start = [], None
    for i, m in enumerate(months):
        if start is None:
            start = m
        if i == len(months) - 1 or months[i + 1] != m + 1:
            runs.append((start, m))
            start = None
    return runs


def spikes(r: pd.DataFrame, z: float = 3.5) -> pd.DataFrame:
    center = r["ratio"].median()
    mad = (r["ratio"] - center).abs().median() * 1.4826
    flagged = r.assign(score=(r["ratio"] - center) / mad)
    return flagged[flagged["score"].abs() >= z]


def level_shifts(r: pd.DataFrame, min_shift: float = 0.07, min_t: float = 3.0, min_side: int = 3) -> list[dict]:
    found = []
    for (cc, supplier), g in r.sort_values("m").groupby(LINE):
        x = g["ratio"].to_numpy()
        best = None
        for k in range(min_side, len(x) - min_side + 1):
            a, b = x[:k], x[k:]
            se = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
            t = abs(b.mean() - a.mean()) / se if se else 0.0
            if best is None or t > best[0]:
                best = (t, k, b.mean() - a.mean())
        if best and best[0] >= min_t and abs(best[2]) >= min_shift:
            t, k, shift = best
            months = g["m"].to_numpy()
            found.append({"cost_centre": cc, "supplier": supplier, "directorate": g["directorate"].iloc[0],
                          "from_month": int(months[k]), "to_month": int(months[-1]),
                          "kind": "level shift", "ratio_change_pct": shift * 100, "strength": t})
    return found


def detect(df: pd.DataFrame, z: float = 3.5) -> pd.DataFrame:
    """One row per event: line, months, kind, how far off plan and the money involved."""
    r = _ratios(df)
    center = r["ratio"].median()
    events = []
    s = spikes(r, z)
    for (cc, supplier), g in s.groupby(LINE):
        for lo, hi in _runs(sorted(g["m"])):
            part = g[g["m"].between(lo, hi)]
            events.append({"cost_centre": cc, "supplier": supplier, "directorate": part["directorate"].iloc[0],
                           "from_month": lo, "to_month": hi, "kind": "spike",
                           "ratio_change_pct": (part["ratio"].mean() - center) * 100,
                           "strength": part["score"].abs().max()})
    shifts = level_shifts(r)
    spiked = {(e["cost_centre"], e["supplier"]) for e in events}
    events += [e for e in shifts if (e["cost_centre"], e["supplier"]) not in spiked]
    out = pd.DataFrame(events, columns=["cost_centre", "supplier", "directorate", "from_month", "to_month",
                                        "kind", "ratio_change_pct", "strength"])
    if out.empty:
        return out.assign(excess_brl=[])
    window = r.merge(out[LINE + ["from_month", "to_month"]], on=LINE)
    window = window[window["m"].between(window["from_month"], window["to_month"])]
    money = (window.assign(excess=window["actual_brl"] - window["budget_brl"])
             .groupby(LINE + ["from_month"])["excess"].sum().rename("excess_brl").reset_index())
    out = out.merge(money, on=LINE + ["from_month"], how="left")
    return out.sort_values("excess_brl", key=abs, ascending=False).round(2).reset_index(drop=True)


def score_against(events: pd.DataFrame, planted: list[tuple]) -> dict:
    """Compare detected events with the stories planted in the synthetic data.

    A planted story counts as found when an event on its line overlaps its
    months; an event that overlaps no planted story is a false alarm.
    """
    def matches(event, story) -> bool:
        key, months = story[0], set(story[1])
        on_line = key == event["supplier"] or event["cost_centre"].startswith(key)
        return on_line and bool(months & set(range(event["from_month"], event["to_month"] + 1)))

    found = [s for s in planted if any(matches(e, s) for _, e in events.iterrows())]
    false = [e for _, e in events.iterrows() if not any(matches(e, s) for s in planted)]
    planted_months = {(s[0], m) for s in planted for m in s[1]}
    flagged_months = {(s[0], m) for s in planted for _, e in events.iterrows() if matches(e, s)
                      for m in range(e["from_month"], e["to_month"] + 1) if m in s[1]}
    return {"stories_planted": len(planted), "stories_found": len(found), "events": len(events),
            "false_alarms": len(false), "planted_months": len(planted_months),
            "planted_months_flagged": len(flagged_months), "missed": [s[0] for s in planted if s not in found]}
