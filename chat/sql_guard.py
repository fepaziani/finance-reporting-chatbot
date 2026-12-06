"""Checks every query the model writes before it touches the database.

The model only gets to read one table. A query must be a single SELECT,
reference nothing but `fact_budget` (and its own CTEs), call no function that
reads files or the network, and it gets a LIMIT if it has none. The
connection is also opened read-only, so a query that slipped through still
could not change anything.
"""
from __future__ import annotations

import sqlglot
from sqlglot import exp

ALLOWED_TABLES = {"fact_budget"}
BLOCKED_FUNCTIONS = {
    "read_csv", "read_csv_auto", "read_parquet", "read_json", "read_json_auto", "read_text",
    "read_blob", "glob", "parquet_scan", "csv_scan", "sniff_csv", "httpfs", "query_table",
}
WRITE_NODES = (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Alter,
               exp.Command, exp.Copy, exp.Merge, exp.Pragma, exp.Set, exp.TruncateTable)
MAX_ROWS = 200


class GuardError(ValueError):
    pass


def check(sql: str) -> str:
    """Return a safe version of the query or raise GuardError explaining why not."""
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.ParseError as exc:
        raise GuardError(f"could not parse the query: {exc}") from exc
    if len(statements) != 1:
        raise GuardError("send exactly one statement")
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        raise GuardError("only SELECT queries are allowed")
    if any(isinstance(node, WRITE_NODES) for node in tree.walk()):
        raise GuardError("the query tries to change data or settings")

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        if not name and table.this is not None:   # table function in FROM, e.g. read_csv(...)
            raise GuardError("table functions are not allowed")
        if name not in ALLOWED_TABLES | cte_names:
            raise GuardError(f"unknown table '{table.name}'; the only table is fact_budget")
    for func in tree.find_all(exp.Func):
        name = (func.name or func.sql_name() or "").lower()
        if name in BLOCKED_FUNCTIONS or isinstance(func, (exp.ReadCSV, exp.ReadParquet)):
            raise GuardError(f"function '{name}' is not allowed")

    if isinstance(tree, exp.Select) and not tree.args.get("limit"):
        tree = tree.limit(MAX_ROWS)
    return tree.sql(dialect="duckdb")
