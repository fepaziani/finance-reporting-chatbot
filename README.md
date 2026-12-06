# finance-reporting-chatbot

Three budget files kept by three teams, each in its own format, go in. A clean table, a budget-versus-actual report and a chatbot that answers questions about it come out.

This is a rebuild of a project I delivered at Peers Consulting + Technology for the services unit of a large insurer: an R$100M+ budget (OPEX, CAPEX and payroll) tracked in spreadsheets with no common format, where the monthly report took about a month to put together. Mine brought it down to about a day, with a chatbot on top of the cleaned data. The client's data and code stay with the client, so this version runs on synthetic files that copy the problems, and it uses Python where the original used Google Apps Script and Looker Studio. On these files the whole pipeline, from raw spreadsheets to report, runs in under two seconds.

```mermaid
flowchart LR
    A[orcamento_tecnologia_2025.xlsx<br>wide, money as text, subtotals] --> E
    B[operacoes_atendimento_2025.xlsx<br>long, decimal commas] --> E
    C[pessoal_2025.csv<br>English headers, R$ thousands] --> E
    E[ETL<br>parse, unify suppliers,<br>reconcile, validate] --> W[(DuckDB<br>fact_budget)]
    W --> R[report.html]
    W --> Q[chatbot<br>Claude + run_sql tool]
```

## 1. ETL

[`etl/pipeline.py`](etl/pipeline.py) reads the three files and writes one table, `fact_budget`: a row per month, cost centre and supplier, with budget and actual in reais.

What it has to deal with, and how:

- **Three layouts.** One file has a column per month and separate sheets for budget and actuals; one is long, with months as `01/2025`; one is a semicolon CSV in thousands of reais. Each gets its own reader that maps it to the same columns.
- **Money as text.** `R$ 12.345,67`, `12345,67` and `12345.67` all parse to the same number.
- **Subtotals inside the data.** The technology file mixes `TOTAL CC-110` rows with the data. They are dropped, and then used as a check: the rebuilt total of every cost centre must match the file's own subtotal.
- **The same supplier typed six ways.** `MICROSOFT DO BRASIL LTDA`, `Microsoft Brasil` and `microsoft` become `Microsoft` through fuzzy matching against a master list, after stripping legal suffixes. Acronyms such as `AWS` sit in a short alias list, because no similarity score will guess them.
- **Validation before anything is written.** No missing or negative amounts, no unknown nature, no duplicate month, cost centre and supplier, no supplier outside the master list. If any check fails, the pipeline stops.

Every run writes a [data quality log](data/warehouse/quality.md): rows read and dropped per file, each subtotal reconciliation and the full table of supplier names it unified.

## 2. Report

[`report/build_report.py`](report/build_report.py) queries the warehouse and writes a self-contained [`reports/report.html`](reports/report.html).

On the synthetic year the budget is R$150.8 million and actuals come to R$152.9 million (+1.4%). The data hides three stories, and the overrun chart surfaces all of them: the cloud bill jumped after a migration in July (Amazon Web Services, +R$2.1 million), the home-assistance network ran over in its seasonal peaks (+R$1.1 million) and technology payroll grew ahead of plan.

![Budget and actual by month](reports/monthly.png)

![Largest overruns](reports/overruns.png)

## 3. Chatbot

[`chat/assistant.py`](chat/assistant.py) answers questions in Portuguese or English by querying the warehouse, never from memory.

- Claude gets the schema, a short glossary (orçado, realizado, estouro) and one tool, `run_sql`.
- Every query it writes passes through [`chat/sql_guard.py`](chat/sql_guard.py) first: one SELECT only, no table but `fact_budget`, no functions that read files, a row limit added when missing. The DuckDB connection is also read-only, so a query that got past the guard still could not change anything.
- A rejected or failing query goes back to the model as an error message, and the model fixes it and tries again.
- The answer comes with every query that produced it, so each number can be traced.

```bash
python -m chat "Qual diretoria mais estourou o orçamento em 2025?"
```

[`eval/questions.yaml`](eval/questions.yaml) holds ten questions with a reference query each. `python -m eval.run_eval` asks the assistant all ten and counts a question as right when the last query it ran returns the reference numbers.

## Run it

```bash
pip install -r requirements.txt
python data/generate_sources.py      # the messy source files
python -m etl.pipeline               # warehouse + quality log
python -m report.build_report        # reports/report.html
export ANTHROPIC_API_KEY=...         # only the chatbot and the eval need it
python -m chat
python -m eval.run_eval
pytest
```

`ANTHROPIC_MODEL` picks the model (default `claude-sonnet-5-5`).

## Tests

`pytest` runs without an API key: the ETL end to end with its reconciliations, the SQL guard against destructive and file-reading queries, the chatbot loop with Claude replaced by a scripted fake (including a rejected query that the model then fixes), and the evaluation's comparison rule.

## Notes

All companies, suppliers and amounts are synthetic. Rebuilt from scratch with Claude Code.
