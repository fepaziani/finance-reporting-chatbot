"""Dashboard and chat for the 2025 budget.

    streamlit run app.py

The dashboard tabs run on the warehouse alone. The analyst tab needs Anthropic
credentials (ANTHROPIC_API_KEY, `ant auth login`, or a key typed in the
sidebar for this browser session only).
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analysis import DB, DIRECTORATES, NATURES, anomalies, forecast, load, variance
from data.generate_sources import PLANTED

ROOT = Path(__file__).resolve().parent
# Colours: categorical blue/orange for actual/budget, a blue<->red diverging pair for under/over plan.
ACTUAL, BUDGET, OVER, UNDER, NEUTRAL = "#257de0", "#f47230", "#dc3c3d", "#257de0", "#9c9c9c"
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

st.set_page_config(page_title="Budget vs actual 2025", layout="wide")


def brl(x: float, signed: bool = False) -> str:
    sign = "+" if signed and x > 0 else ("−" if x < 0 else "")
    return f"{sign}R$ {abs(x) / 1e6:,.1f} mi".replace(",", "X").replace(".", ",").replace("X", ".")


def style(fig: go.Figure, height: int = 340, legend: bool = True) -> go.Figure:
    fig.update_layout(height=height, margin=dict(l=8, r=8, t=64, b=8), plot_bgcolor="white",
                      font=dict(color=INK, size=13), hoverlabel=dict(bgcolor="white"), barcornerradius=4,
                      bargap=0.3, bargroupgap=0.08, showlegend=legend,
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=1, xanchor="right", title=None))
    fig.update_xaxes(showgrid=False, linecolor=GRID, tickfont=dict(color=MUTED))
    fig.update_yaxes(gridcolor=GRID, zeroline=True, zerolinecolor="#bdbdbd", tickfont=dict(color=MUTED))
    return fig


def table(frame: pd.DataFrame, drop: tuple[str, ...] = ()) -> None:
    """Money in R$, percentages with one decimal, readable headers."""
    frame = frame.drop(columns=[c for c in drop if c in frame.columns])
    config = {}
    for c in frame.columns:
        label = c.replace("_brl", "").replace("_pct", " %").replace("_", " ")
        if c.endswith("_brl"):
            config[c] = st.column_config.NumberColumn(label, format="R$ %,.0f")
        elif c.endswith("_pct"):
            config[c] = st.column_config.NumberColumn(label, format="%+.1f%%")
        else:
            config[c] = st.column_config.Column(label)
    st.dataframe(frame, hide_index=True, use_container_width=True, column_config=config)


@st.cache_data
def fact() -> pd.DataFrame:
    if not DB.exists():   # a fresh clone or a hosted demo: build the warehouse first
        from data import generate_sources
        from etl import pipeline
        generate_sources.main()
        pipeline.run()
    return load()


df = fact()

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("Filters")
    directorate = st.selectbox("Directorate", ["All", *DIRECTORATES])
    nature = st.selectbox("Nature", ["All", *NATURES], help="PESSOAL is payroll.")
    as_of = st.slider("Books closed through", 3, 11, 9, format="%d",
                      help="The forecast tab acts as if only these months were closed.")
    st.caption(f"Closed through **{MONTHS[as_of - 1]}**.")
    st.divider()
    typed_key = st.text_input("Anthropic API key (optional)", type="password",
                              help="Used only in this browser session, for the analyst tab. Never stored.")
    st.divider()
    st.caption("All companies, suppliers and amounts are synthetic. "
               "[Source code](https://github.com/fepaziani/finance-reporting-chatbot)")

filters = {"directorate": None if directorate == "All" else directorate,
           "nature": None if nature == "All" else nature}
view = df
if filters["directorate"]:
    view = view[view["directorate"] == filters["directorate"]]
if filters["nature"]:
    view = view[view["nature"] == filters["nature"]]

# ---------------------------------------------------------------- header
st.title("Budget vs actual, 2025")
st.caption("Services unit of a fictional insurer · three messy spreadsheets unified by the ETL in this repo · "
           "synthetic data")
budget, actual = view["budget_brl"].sum(), view["actual_brl"].sum()
fc = forecast.year_end(df, as_of=as_of, by="nature", **filters) if not view.empty else None
k1, k2, k3, k4 = st.columns(4)
k1.metric("Budget", brl(budget))
k2.metric("Actual", brl(actual))
k3.metric("Variance", brl(actual - budget, signed=True), f"{(actual / budget - 1) * 100:+.1f}%", delta_color="inverse")
if fc is not None:
    rr = fc["run_rate_forecast_brl"].sum()
    k4.metric(f"Run-rate forecast at {MONTHS[as_of - 1]} close", brl(rr),
              f"{(rr / fc['full_year_budget_brl'].sum() - 1) * 100:+.1f}% vs budget", delta_color="inverse")

tab_chat, tab_overview, tab_var, tab_fc, tab_anom, tab_quality = st.tabs(
    ["Ask the analyst", "Overview", "Variance", "Forecast", "Anomalies", "Data quality"])

# ---------------------------------------------------------------- overview
with tab_overview:
    monthly = view.groupby(view["month"].dt.month)[["budget_brl", "actual_brl"]].sum().reset_index()
    fig = go.Figure()
    fig.add_bar(x=[MONTHS[m - 1] for m in monthly["month"]], y=monthly["budget_brl"] / 1e6, name="Budget",
                marker_color=BUDGET, hovertemplate="Budget %{x}: R$ %{y:.2f} mi<extra></extra>")
    fig.add_bar(x=[MONTHS[m - 1] for m in monthly["month"]], y=monthly["actual_brl"] / 1e6, name="Actual",
                marker_color=ACTUAL, hovertemplate="Actual %{x}: R$ %{y:.2f} mi<extra></extra>")
    fig.update_layout(title="Budget and actual by month (R$ million)")
    st.plotly_chart(style(fig), use_container_width=True)

    by_dir = variance.drivers(df, by="directorate", top=10, **filters)
    st.subheader("By directorate")
    table(by_dir, drop=("share_of_net_variance_pct",))

# ---------------------------------------------------------------- variance
with tab_var:
    by = st.radio("Explain the variance by", ["supplier", "cost_centre", "directorate", "nature", "month"],
                  horizontal=True)
    if view.empty:
        st.info("No rows for these filters.")
    else:
        b = variance.bridge(df, by=by, top=6, **filters)
        fig = go.Figure(go.Waterfall(
            x=b["step"], y=b["value_brl"] / 1e6,
            measure=["absolute"] + ["relative"] * (len(b) - 2) + ["total"],
            increasing=dict(marker_color=OVER), decreasing=dict(marker_color=UNDER),
            totals=dict(marker_color=NEUTRAL), connector=dict(line=dict(color=GRID)),
            text=[f"{v / 1e6:+.2f}" if k == "relative" else f"{v / 1e6:.1f}" for v, k in zip(b["value_brl"], b["kind"])],
            textposition="outside", hovertemplate="%{x}: R$ %{y:.2f} mi<extra></extra>"))
        lo = min(b.loc[b["kind"] == "total", "value_brl"]) / 1e6
        fig.update_layout(title="From budget to actual: the largest drivers (R$ million; red over plan, blue under)")
        fig.update_yaxes(range=[lo * 0.97, max(b.loc[b["kind"] == "total", "value_brl"]) / 1e6 * 1.02])
        st.plotly_chart(style(fig, 380, legend=False), use_container_width=True)
        table(variance.drivers(df, by=by, top=30, **filters), drop=("share_of_net_variance_pct",))

# ---------------------------------------------------------------- forecast
with tab_fc:
    if view.empty:
        st.info("No rows for these filters.")
    else:
        by_dir = forecast.year_end(df, as_of=as_of, by="directorate", **filters)
        fig = go.Figure()
        for method, colour, name in (("plan", NEUTRAL, "Plan forecast"), ("run_rate", ACTUAL, "Run-rate forecast")):
            gap = (by_dir[f"{method}_forecast_brl"] - by_dir["full_year_budget_brl"]) / 1e6
            fig.add_bar(y=by_dir["directorate"], x=gap, orientation="h", name=name, marker_color=colour,
                        text=[f"{v:+.2f}" for v in gap], textposition="outside",
                        hovertemplate=name + ", %{y}: %{x:+.2f} mi vs budget<extra></extra>")
        fig.update_layout(title=f"Year-end landing against budget, books closed in {MONTHS[as_of - 1]} "
                                "(R$ million; right of zero is over budget)")
        fig.update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)")
        fig.update_xaxes(zeroline=True, zerolinecolor="#9c9c9c", showgrid=True, gridcolor=GRID)
        st.plotly_chart(style(fig, 300), use_container_width=True)
        c1, c2 = st.columns([3, 2])
        with c1:
            st.subheader("By directorate")
            table(forecast.year_end(df, as_of=as_of, by="directorate", **filters)[
                ["directorate", "full_year_budget_brl", "plan_forecast_brl", "run_rate_forecast_brl",
                 "run_rate_vs_budget_pct"]])
        with c2:
            st.subheader("Backtest")
            bt = forecast.backtest(df)
            fig = go.Figure()
            fig.add_scatter(x=[MONTHS[m - 1] for m in bt["closed_through_month"]], y=bt["plan_wape_pct"],
                            name="Plan", line=dict(color=NEUTRAL, width=2), mode="lines+markers", marker=dict(size=8))
            fig.add_scatter(x=[MONTHS[m - 1] for m in bt["closed_through_month"]], y=bt["run_rate_wape_pct"],
                            name="Run-rate", line=dict(color=ACTUAL, width=2), mode="lines+markers", marker=dict(size=8))
            fig.update_traces(hovertemplate="closed in %{x}: %{y:.2f}% error<extra></extra>")
            fig.update_layout(title="Forecast error by closing month (WAPE %)")
            st.plotly_chart(style(fig, 300), use_container_width=True)
            st.caption("Each closing month forecasts every cost centre × supplier line and compares with the year's "
                       "real total. Run-rate wins once the July cloud jump has three months of history.")

# ---------------------------------------------------------------- anomalies
with tab_anom:
    events = anomalies.detect(df)
    r = anomalies._ratios(df)
    r["line"] = r["supplier"] + " · " + r["cost_centre"].str.split().str[0]
    grid = r.pivot_table(index="line", columns="m", values="ratio")
    grid = grid.loc[(grid - 1).abs().max(axis=1).sort_values().index]
    pct = (grid - 1) * 100
    fig = go.Figure(go.Heatmap(
        z=pct.values, x=MONTHS, y=pct.index, zmid=0, zmin=-60, zmax=60, xgap=2, ygap=2,
        colorscale=[[0, "#1757ac"], [0.5, "#efefef"], [1, "#b8292a"]],
        colorbar=dict(title="actual vs<br>budget %"), hovertemplate="%{y}<br>%{x}: %{z:+.1f}%<extra></extra>"))
    fig.update_layout(title="Actual against budget, every line and month (blue under, red over)")
    st.plotly_chart(style(fig, 560, legend=False), use_container_width=True)
    st.subheader("What the detector flagged")
    table(events.assign(months=[f"{MONTHS[a - 1]}–{MONTHS[b - 1]}" if a != b else MONTHS[a - 1]
                                for a, b in zip(events["from_month"], events["to_month"])])
          [["supplier", "cost_centre", "months", "kind", "ratio_change_pct", "excess_brl"]])
    score = anomalies.score_against(events, PLANTED)
    st.caption(f"The synthetic data hides {score['stories_planted']} stories. The detector finds "
               f"{score['stories_found']} of them and {score['planted_months_flagged']} of their "
               f"{score['planted_months']} months, with {score['false_alarms']} false alarms. Its thresholds were "
               "chosen on this same data, so this shows the method working, not a validated accuracy.")

# ---------------------------------------------------------------- data quality
with tab_quality:
    st.markdown((ROOT / "data" / "warehouse" / "quality.md").read_text(encoding="utf-8"))

# ---------------------------------------------------------------- chat
SUGGESTED = [
    "Qual diretoria mais estourou o orçamento em 2025, e por quê?",
    "Fechando setembro, onde cada diretoria deve terminar o ano?",
    "Tem alguma coisa estranha nos gastos que eu deveria olhar?",
    "Show me AWS budget and actual month by month.",
]


def has_credentials() -> bool:
    return bool(typed_key or os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")
                or (Path.home() / ".config" / "anthropic").exists())


def chart_figure(chart) -> go.Figure:
    fig = go.Figure()
    colours = [ACTUAL, BUDGET, "#00b894"]
    for colour, col in zip(colours, chart.y):
        if chart.kind == "line":
            fig.add_scatter(x=chart.data[chart.x], y=chart.data[col], name=col, line=dict(color=colour, width=2),
                            mode="lines+markers", marker=dict(size=8))
        else:
            horizontal = chart.kind == "barh"
            fig.add_bar(x=chart.data[col] if horizontal else chart.data[chart.x],
                        y=chart.data[chart.x] if horizontal else chart.data[col],
                        orientation="h" if horizontal else "v", name=col, marker_color=colour)
    fig.update_layout(title=chart.title)
    return style(fig, 320, legend=len(chart.y) > 1)


def render(answer) -> None:
    st.markdown(answer.text)
    for chart in answer.charts:
        st.plotly_chart(chart_figure(chart), use_container_width=True)
    if answer.steps:
        with st.expander(f"How I got this · {len(answer.steps)} step(s)"):
            for i, s in enumerate(answer.steps, 1):
                st.markdown(f"**{i}. `{s.tool}`** " + (f"→ {s.rows} rows" if s.ok else f"→ error, retried: {s.error}"))
                if s.sql:
                    st.code(s.sql, language="sql")
                elif s.input:
                    st.json(s.input, expanded=False)
    u = answer.usage
    cost = u.cost_usd(st.session_state.session.model)
    st.caption(f"{u.input_tokens:,} input tokens ({u.cache_read_tokens:,} from cache), {u.output_tokens:,} output"
               + (f" · about US$ {cost:.3f}" if cost else ""))


with tab_chat:
    st.markdown("Ask in Portuguese or English. The analyst answers only from what its tools return: SQL on the "
                "warehouse, variance drivers, a year-end forecast and an anomaly scan. Every step is listed under "
                "the answer.")
    if not has_credentials():
        st.info("Add an Anthropic API key in the sidebar (or set `ANTHROPIC_API_KEY`, or run `ant auth login`) "
                "to talk to the analyst. The other tabs work without one.")
    else:
        if "session" not in st.session_state:
            from anthropic import Anthropic

            from chat.assistant import Session
            client = Anthropic(api_key=typed_key) if typed_key else Anthropic()
            st.session_state.session, st.session_state.history = Session(client=client), []
        for question, answer in st.session_state.history:
            st.chat_message("user").markdown(question)
            with st.chat_message("assistant"):
                render(answer)
        cols = st.columns(len(SUGGESTED))
        picked = next((q for c, q in zip(cols, SUGGESTED) if c.button(q, use_container_width=True)), None)
        question = st.chat_input("Ask about the 2025 budget") or picked
        if question:
            st.chat_message("user").markdown(question)
            with st.chat_message("assistant"), st.spinner("Working on it..."):
                answer = st.session_state.session.ask(question)
                render(answer)
            st.session_state.history.append((question, answer))
