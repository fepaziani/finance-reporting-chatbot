"""Build the monthly budget-versus-actual report from the warehouse.

One self-contained HTML file (charts embedded) plus the charts as PNG.
The report is regenerated from scratch every run, which is what made the
monthly close take a day instead of a month.

    python -m report.build_report
"""
from __future__ import annotations

import base64
import io
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "warehouse" / "finance.duckdb"
OUT = ROOT / "reports"
INK, MUTED, BUDGET, ACTUAL, OVER = "#1B2333", "#5A6475", "#9DB4D6", "#1D4E89", "#B23B3B"


def brl(x: float, millions: bool = False) -> str:
    if millions:
        return f"R$ {x / 1e6:,.1f} mi".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {x:,.0f}".replace(",", ".")


def queries(con) -> dict[str, pd.DataFrame]:
    q = lambda sql: con.execute(sql).df()
    return {
        "totals": q("SELECT SUM(budget_brl) budget, SUM(actual_brl) actual FROM fact_budget"),
        "monthly": q("""SELECT month, SUM(budget_brl) budget, SUM(actual_brl) actual
                        FROM fact_budget GROUP BY month ORDER BY month"""),
        "directorate": q("""SELECT directorate, SUM(budget_brl) budget, SUM(actual_brl) actual,
                                   SUM(actual_brl) - SUM(budget_brl) variance,
                                   (SUM(actual_brl) / SUM(budget_brl) - 1) * 100 variance_pct
                            FROM fact_budget GROUP BY directorate ORDER BY variance DESC"""),
        "overruns": q("""SELECT cost_centre_code || ' ' || cost_centre AS cost_centre, supplier,
                                SUM(actual_brl) - SUM(budget_brl) variance,
                                (SUM(actual_brl) / SUM(budget_brl) - 1) * 100 variance_pct
                         FROM fact_budget GROUP BY 1, 2
                         HAVING SUM(actual_brl) > SUM(budget_brl)
                         ORDER BY variance DESC LIMIT 5"""),
        "nature": q("""SELECT nature, SUM(budget_brl) budget, SUM(actual_brl) actual
                       FROM fact_budget GROUP BY nature ORDER BY budget DESC"""),
    }


def monthly_chart(df: pd.DataFrame) -> bytes:
    fig, ax = plt.subplots(figsize=(8, 3.2))
    labels = pd.to_datetime(df["month"]).dt.strftime("%b")
    x = range(len(df))
    ax.bar([i - 0.2 for i in x], df["budget"] / 1e6, width=0.4, color=BUDGET, label="Budget")
    ax.bar([i + 0.2 for i in x], df["actual"] / 1e6, width=0.4, color=ACTUAL, label="Actual")
    ax.set_xticks(list(x), labels)
    ax.set_ylabel("R$ million", color=MUTED)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, ncols=2, loc="upper left")
    ax.set_ylim(0, max(df["actual"].max(), df["budget"].max()) / 1e6 * 1.18)
    ax.set_title("Budget and actual by month, 2025", loc="left", color=INK)
    return _png(fig)


def overrun_chart(df: pd.DataFrame) -> bytes:
    fig, ax = plt.subplots(figsize=(8, 2.8))
    labels = [f"{s}  ({c.split()[0]})" for c, s in zip(df["cost_centre"], df["supplier"])][::-1]
    ax.barh(labels, (df["variance"] / 1e6)[::-1], color=OVER)
    for i, v in enumerate((df["variance"] / 1e6)[::-1]):
        ax.text(v, i, f"  +{v:,.1f}", va="center", color=INK, fontsize=9)
    ax.set_xlabel("Overrun, R$ million", color=MUTED)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_title("Largest overruns by supplier and cost centre", loc="left", color=INK)
    ax.set_xlim(0, df["variance"].max() / 1e6 * 1.25)
    return _png(fig)


def _png(fig) -> bytes:
    buffer = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buffer, format="png", dpi=160)
    plt.close(fig)
    return buffer.getvalue()


def table(df: pd.DataFrame, money: list[str], pct: list[str]) -> str:
    out = df.copy()
    for c in money:
        out[c] = out[c].map(brl)
    for c in pct:
        out[c] = out[c].map(lambda v: f"{v:+.1f}%")
    return out.to_html(index=False, border=0, classes="t")


def build() -> Path:
    with duckdb.connect(str(DB), read_only=True) as con:
        data = queries(con)
    OUT.mkdir(exist_ok=True)
    charts = {"monthly.png": monthly_chart(data["monthly"]), "overruns.png": overrun_chart(data["overruns"])}
    for name, png in charts.items():
        (OUT / name).write_bytes(png)
    img = lambda n: f'<img alt="" src="data:image/png;base64,{base64.b64encode(charts[n]).decode()}">'
    t = data["totals"].iloc[0]
    variance = t["actual"] - t["budget"]
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Budget vs actual, 2025</title>
<style>
body{{font-family:system-ui,sans-serif;color:{INK};max-width:900px;margin:2rem auto;padding:0 1rem}}
.kpis{{display:flex;gap:2.5rem;margin:1rem 0 1.5rem}} .kpis div{{font-size:.9rem;color:{MUTED}}}
.kpis b{{display:block;font-size:1.5rem;color:{INK}}} img{{width:100%;margin:1rem 0}}
table.t{{border-collapse:collapse;width:100%;font-size:.92rem}} .t th{{text-align:left;border-bottom:2px solid {INK};padding:.4rem}}
.t td{{padding:.35rem .4rem;border-bottom:1px solid #ddd}} footer{{color:{MUTED};font-size:.8rem;margin-top:2rem}}
</style></head><body>
<h1>Budget vs actual, 2025</h1>
<p>Services unit of a fictional insurer. Generated from <code>data/warehouse/finance.duckdb</code>.</p>
<div class="kpis"><div><b>{brl(t['budget'], True)}</b>Budget</div><div><b>{brl(t['actual'], True)}</b>Actual</div>
<div><b>{'+' if variance >= 0 else ''}{brl(variance, True)}</b>Variance ({(t['actual'] / t['budget'] - 1) * 100:+.1f}%)</div></div>
{img("monthly.png")}
<h2>By directorate</h2>{table(data['directorate'], ['budget', 'actual', 'variance'], ['variance_pct'])}
<h2>Where the money went over</h2>{img("overruns.png")}
{table(data['overruns'], ['variance'], ['variance_pct'])}
<h2>By nature</h2>{table(data['nature'], ['budget', 'actual'], [])}
<footer>Synthetic data. Rebuild with <code>python -m report.build_report</code>.</footer>
</body></html>"""
    path = OUT / "report.html"
    path.write_text(html, encoding="utf-8")
    print(f"Report written to {path.relative_to(ROOT)}")
    return path


if __name__ == "__main__":
    build()
