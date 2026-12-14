# finance-reporting-chatbot

[![CI](https://github.com/fepaziani/finance-reporting-chatbot/actions/workflows/ci.yml/badge.svg)](https://github.com/fepaziani/finance-reporting-chatbot/actions/workflows/ci.yml)

Three budget files kept by three teams, each in its own format, go in. A clean table, a dashboard and an analyst agent that answers questions about the budget come out: what was spent, why it went over, where the year will land and what looks wrong.

This is a rebuild of a project I delivered at a consulting firm for the services unit of a large insurer: an R$100M+ budget (OPEX, CAPEX and payroll) tracked in spreadsheets with no common format, where the monthly report took about a month to put together. Mine brought it down to about a day, with a chatbot on top of the cleaned data. The client's data and code stay with the client, so this version runs on synthetic files that copy the problems, and it uses Python where the original used Google Apps Script and Looker Studio.

![Variance tab: from budget to actual, driver by driver](docs/variance.png)

```mermaid
flowchart LR
    A[orcamento_tecnologia_2025.xlsx<br>wide, money as text, subtotals] --> E
    B[operacoes_atendimento_2025.xlsx<br>long, decimal commas] --> E
    C[pessoal_2025.csv<br>English headers, R$ thousands] --> E
    E[ETL<br>parse, unify suppliers,<br>reconcile, validate] --> W[(DuckDB<br>fact_budget)]
    W --> N[analysis<br>variance drivers, forecast,<br>anomaly scan]
    N --> D[Streamlit dashboard]
    N --> Q[analyst agent<br>Claude + 5 tools]
    W --> Q
```

## Run it

```bash
pip install -r requirements.txt
python data/generate_sources.py      # the messy source files
python -m etl.pipeline               # warehouse + data quality log
streamlit run app.py                 # dashboard and chat at http://localhost:8501
python -m report.build_report        # or a static HTML report, reports/report.html
```

The dashboard works without an API key. For the analyst, run `ant auth login` or set `ANTHROPIC_API_KEY` (or paste a key in the sidebar; it lives only in that browser session). `docker build -t finance . && docker run -p 8501:8501 -e ANTHROPIC_API_KEY finance` runs the whole thing in a container.

## 1. ETL

[`etl/pipeline.py`](etl/pipeline.py) reads the three files and writes one table, `fact_budget`: a row per month, cost centre and supplier, with budget and actual in reais.

- **Three layouts.** One file has a column per month and separate sheets for budget and actuals; one is long, with months as `01/2025`; one is a semicolon CSV in thousands of reais. Each gets its own reader that maps it to the same columns.
- **Money as text.** `R$ 12.345,67`, `12345,67` and `12345.67` all parse to the same number.
- **Subtotals inside the data.** The technology file mixes `TOTAL CC-110` rows with the data. They are dropped, and then used as a check: the rebuilt total of every cost centre must match the file's own subtotal.
- **The same supplier typed six ways.** `MICROSOFT DO BRASIL LTDA`, `Microsoft Brasil` and `microsoft` become `Microsoft` through fuzzy matching against a master list, after stripping legal suffixes. Acronyms such as `AWS` sit in a short alias list, because no similarity score will guess them.
- **Validation before anything is written.** No missing or negative amounts, no unknown nature, no duplicate month, cost centre and supplier, no supplier outside the master list. If any check fails, the pipeline stops.

Every run writes a [data quality log](data/warehouse/quality.md): rows read and dropped per file, each subtotal reconciliation and the table of supplier names it unified.

## 2. Analysis

Three analyses in [`analysis/`](analysis), each a plain function over the warehouse. The dashboard draws them, the agent calls them as tools and the tests check them, so all three see the same numbers.

**Variance drivers** ([`variance.py`](analysis/variance.py)). Splits actual minus budget across suppliers, cost centres, directorates, natures or months, ranks the items by how much they explain and builds the budget-to-actual bridge in the chart above. On the synthetic year the budget is R$150.8 million and actuals come to R$152.9 million (+1.4%); the cloud bill alone explains R$2.1 million of the overrun, and a paused project in Q4 gives back R$0.9 million.

**Year-end forecast** ([`forecast.py`](analysis/forecast.py)). Pick the last closed month and it forecasts every line two ways: *plan* (spent so far plus the budget still to come) and *run-rate* (the remaining budget scaled by how far the last three months ran from plan). Because the data covers the whole year, every forecast can be checked against what the year actually came to. The backtest does that for each closing month, line by line:

| Books closed through | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov |
|---|---|---|---|---|---|---|---|---|---|
| Plan, WAPE % | 3.8 | 3.8 | 3.8 | 3.7 | 3.4 | 3.1 | 2.4 | 1.7 | 1.2 |
| Run-rate, WAPE % | 6.3 | 5.0 | 4.3 | 3.9 | 3.2 | 2.7 | 1.5 | 0.9 | 0.7 |

Run-rate is worse early in the year, when three months of noise get projected onto nine, and better from the July close on, once the changes in level (the cloud migration, payroll hires) have shown up in the recent months. Neither is always right, which is why the dashboard shows both.

![Forecast tab](docs/forecast.png)

**Anomaly scan** ([`anomalies.py`](analysis/anomalies.py)). Looks at actual over budget for every line and month, with no hint of where to look. Two detectors: a robust z-score (median and MAD, so the anomalies do not widen the band they are judged against) for one-off spikes, and a split-point test for lines that step up or down and stay there, which catches changes too small to stand out month by month.

The synthetic data hides four stories ([`PLANTED`](data/generate_sources.py)): the cloud bill jumping in July, a seasonal peak in the home-assistance network, a project paused in Q4 and technology payroll running ahead of plan. The scan finds all four, flags 17 of their 20 months and raises no false alarm. The thresholds were chosen on this same data, so read that as the method working, not as a validated accuracy.

![Anomalies tab: every line and month against budget](docs/anomalies.png)

## 3. Analyst agent

[`chat/assistant.py`](chat/assistant.py) is an agent loop on the Claude API. It answers questions in Portuguese or English with five tools ([`chat/tools.py`](chat/tools.py)) and never from memory:

| Tool | For questions like |
|---|---|
| `run_sql` | "Quanto gastamos com a AWS no segundo semestre?" |
| `variance_drivers` | "Por que a Tecnologia estourou?" |
| `forecast_year_end` | "Fechando setembro, onde cada diretoria termina o ano?" |
| `find_anomalies` | "Tem alguma coisa estranha que eu deveria olhar?" |
| `make_chart` | "Mostra mês a mês o orçado e o realizado da AWS." The chart appears next to the answer. |

How it stays honest and cheap:

- **Read-only by construction.** Every SQL the model writes passes through [`chat/sql_guard.py`](chat/sql_guard.py): one SELECT only, no table but `fact_budget`, no functions that read files, a row limit added when missing. The DuckDB connection is also read-only, so a query that got past the guard still could not change anything.
- **Errors are feedback.** A rejected query, an unknown column or an out-of-range month goes back to the model as an error message, and it fixes the call. Tool schemas are strict, so arguments always have the right shape.
- **Every number is traceable.** The answer lists each tool call, with its SQL and row count, under "How I got this".
- **Follow-ups work.** A `Session` keeps the conversation, so "E só no quarto trimestre?" knows what "só" refers to.
- **Cost is visible.** The system prompt and tools are cached between turns, and every answer shows its tokens and approximate cost.

```bash
python -m chat "Qual diretoria mais estourou o orçamento em 2025, e por quê?"
python -m chat            # a conversation in the terminal; charts go to reports/chat/
```

`ANTHROPIC_MODEL` picks the model (default `claude-opus-5-5`) and `ANTHROPIC_EFFORT` the effort level (default `medium`).

## 4. Evaluation

[`eval/questions.yaml`](eval/questions.yaml) holds 21 questions in six groups: plain SQL (10), variance drivers (3), forecasts (3), anomalies (1), two-turn follow-ups (2) and questions the table cannot answer (2, such as the 2024 budget or headcount). Each has a reference: a SQL query, a tool call, or "no data". An answer counts as right when the last result the agent produced holds the reference numbers; for the unanswerable ones, when it produced no rows to back a number.

```bash
python -m eval.run_eval --gold-only   # checks every reference runs; no API calls (this runs in CI)
python -m eval.run_eval               # asks the agent; writes eval/results.json with accuracy, time and cost per question
```

## Tests

`pytest` runs without an API key, and CI runs it on Python 3.11 to 3.13 together with the linter, the evaluation's references and a check that the dashboard starts. It covers the ETL end to end with its reconciliations, the SQL guard against destructive and file-reading queries, the three analyses (drivers add up to the total variance, the forecast reconciles to budget and actuals, the backtest result, the anomaly scan against the planted stories) and the agent loop with Claude replaced by a scripted fake: tool errors it recovers from, charts, follow-up questions, token accounting and refusals.

## Notes

All companies, suppliers and amounts are synthetic. Rebuilt from scratch with Claude Code.
