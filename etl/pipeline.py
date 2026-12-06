"""Turn three differently shaped budget files into one clean table.

Output: data/warehouse/finance.duckdb with table fact_budget, a CSV copy and
a data-quality log (data/warehouse/quality.md) that reconciles every total.

    python -m etl.pipeline
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd
from rapidfuzz import fuzz, process

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "warehouse"

SUPPLIERS = [  # master data: the names finance wants to see in reports
    "Amazon Web Services", "Microsoft", "Salesforce", "TOTVS", "Tempest Security", "Dell",
    "Accenture", "Rede Credenciada Sul", "Rede Credenciada Sudeste", "Loggi", "Localiza",
    "Atento", "Twilio", "Zendesk", "Folha de pagamento",
]
LEGAL_NOISE = re.compile(r"\b(ltda|s\.?a\.?|inc|do brasil|brasil|servicos|computadores|tecnologia|"
                         r"rent a car|security intelligence|\.com)\b", re.IGNORECASE)
# Acronyms and abbreviations fuzzy matching cannot guess; finance keeps this list.
ALIASES = {"aws": "Amazon Web Services"}
ABBREVIATIONS = {r"\bcred\b\.?": "credenciada"}
MONTHS_PT = {m: i for i, m in enumerate(["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago",
                                         "set", "out", "nov", "dez"], start=1)}
COLUMNS = ["month", "directorate", "cost_centre_code", "cost_centre", "nature", "supplier",
           "budget_brl", "actual_brl", "source_file"]


@dataclass
class QualityLog:
    lines: list[str] = field(default_factory=list)
    supplier_map: dict[str, str] = field(default_factory=dict)

    def add(self, text: str) -> None:
        self.lines.append(text)


def parse_brl(value) -> float:
    """'R$ 1.234,56', '1234,56' and 1234.56 all become 1234.56."""
    if pd.isna(value) or value == "":
        return float("nan")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).replace("R$", "").strip()
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    return float(text)


def clean_supplier(raw: str, log: QualityLog, threshold: int = 80) -> str:
    key = LEGAL_NOISE.sub(" ", str(raw)).lower()
    for pattern, full in ABBREVIATIONS.items():
        key = re.sub(pattern, full, key)
    key = re.sub(r"[^a-z0-9 ]", " ", key).strip()
    if key in ALIASES:
        log.supplier_map[str(raw)] = ALIASES[key]
        return ALIASES[key]
    match = process.extractOne(key, SUPPLIERS, scorer=fuzz.token_set_ratio,
                               processor=lambda s: LEGAL_NOISE.sub(" ", s).lower())
    name = match[0] if match and match[1] >= threshold else f"UNMATCHED: {raw}"
    log.supplier_map[str(raw)] = name
    return name


def read_tech(log: QualityLog) -> pd.DataFrame:
    path = RAW / "orcamento_tecnologia_2025.xlsx"
    frames = {}
    for sheet, measure in (("Orçado", "budget_brl"), ("Realizado", "actual_brl")):
        df = pd.read_excel(path, sheet_name=sheet, dtype=str)
        blank = df["Centro de Custo"].isna()
        totals = df["Centro de Custo"].fillna("").str.startswith("TOTAL")
        log.add(f"- `{path.name}` / {sheet}: {len(df)} rows read, {blank.sum()} blank and "
                f"{totals.sum()} subtotal rows dropped")
        subtotal_rows = df[totals]
        df = df[~blank & ~totals]
        long = df.melt(id_vars=["Centro de Custo", "Fornecedor", "Natureza"], var_name="label", value_name=measure)
        long[measure] = long[measure].map(parse_brl)
        long["month"] = long["label"].map(lambda s: pd.Timestamp(2025, MONTHS_PT[s.split("/")[0]], 1))
        # The file carries its own subtotals; they must match what we rebuild.
        for _, row in subtotal_rows.iterrows():
            code = row["Centro de Custo"].split()[1]
            file_total = sum(parse_brl(row[c]) for c in df.columns[3:])
            ours = long.loc[long["Centro de Custo"].str.startswith(code), measure].sum()
            status = "ok" if abs(file_total - ours) < 1 else f"DIFF {file_total - ours:,.2f}"
            log.add(f"  - subtotal {code} ({sheet}): file {file_total:,.2f} vs rebuilt {ours:,.2f} -> {status}")
        frames[measure] = long.drop(columns="label")
    keys = ["Centro de Custo", "Fornecedor", "Natureza", "month"]
    df = frames["budget_brl"].merge(frames["actual_brl"], on=keys, how="outer", validate="one_to_one")
    return pd.DataFrame({
        "month": df["month"], "directorate": "Tecnologia",
        "cost_centre_code": df["Centro de Custo"].str.split().str[0],
        "cost_centre": df["Centro de Custo"].str.split(n=1).str[1],
        "nature": df["Natureza"].str.upper(), "supplier": df["Fornecedor"].map(lambda s: clean_supplier(s, log)),
        "budget_brl": df["budget_brl"], "actual_brl": df["actual_brl"], "source_file": path.name,
    })


def read_ops(log: QualityLog) -> pd.DataFrame:
    path = RAW / "operacoes_atendimento_2025.xlsx"
    df = pd.read_excel(path, dtype=str)
    log.add(f"- `{path.name}`: {len(df)} rows read")
    return pd.DataFrame({
        "month": pd.to_datetime(df["Competência"], format="%m/%Y"),
        "directorate": df["Diretoria"].str.strip().str.title().str.replace("Operacoes", "Operações"),
        "cost_centre_code": "CC-" + df["CC"].str.strip(),
        "cost_centre": df["Descrição CC"].str.strip(),
        "nature": df["Tipo"].str.upper(),
        "supplier": df["Fornecedor"].map(lambda s: clean_supplier(s, log)),
        "budget_brl": df["Orçado (R$)"].map(parse_brl),
        "actual_brl": df["Realizado (R$)"].map(parse_brl),
        "source_file": path.name,
    })


def read_payroll(log: QualityLog) -> pd.DataFrame:
    path = RAW / "pessoal_2025.csv"
    df = pd.read_csv(path, sep=";")
    log.add(f"- `{path.name}`: {len(df)} rows read, amounts converted from R$ thousands")
    return pd.DataFrame({
        "month": pd.to_datetime(df["month"], format="%Y-%m"),
        "directorate": df["directorate"],
        "cost_centre_code": df["cost_center"].str.split().str[0],
        "cost_centre": df["cost_center"].str.split(n=1).str[1],
        "nature": "PESSOAL", "supplier": "Folha de pagamento",
        "budget_brl": df["budget_k"] * 1000, "actual_brl": df["actual_k"] * 1000,
        "source_file": path.name,
    })


def validate(fact: pd.DataFrame) -> list[str]:
    problems = []
    if fact[["budget_brl", "actual_brl"]].isna().any().any():
        problems.append("missing amounts")
    if (fact[["budget_brl", "actual_brl"]] < 0).any().any():
        problems.append("negative amounts")
    if fact["supplier"].str.startswith("UNMATCHED").any():
        problems.append("suppliers not in master data: "
                        + ", ".join(sorted(fact.loc[fact["supplier"].str.startswith("UNMATCHED"), "supplier"].unique())))
    if not fact["nature"].isin(["OPEX", "CAPEX", "PESSOAL"]).all():
        problems.append("unknown nature values")
    duplicated = fact.duplicated(["month", "cost_centre_code", "supplier"]).sum()
    if duplicated:
        problems.append(f"{duplicated} duplicated month/cost centre/supplier rows")
    return problems


def run() -> pd.DataFrame:
    log = QualityLog()
    fact = pd.concat([read_tech(log), read_ops(log), read_payroll(log)], ignore_index=True)
    fact["month"] = pd.to_datetime(fact["month"]).dt.date
    fact[["budget_brl", "actual_brl"]] = fact[["budget_brl", "actual_brl"]].round(2)
    fact = fact[COLUMNS].sort_values(["month", "directorate", "cost_centre_code", "supplier"]).reset_index(drop=True)

    problems = validate(fact)
    if problems:
        raise SystemExit("Validation failed: " + "; ".join(problems))

    OUT.mkdir(parents=True, exist_ok=True)
    fact.to_csv(OUT / "fact_budget.csv", index=False)
    db_path = OUT / "finance.duckdb"
    db_path.unlink(missing_ok=True)
    with duckdb.connect(str(db_path)) as con:
        con.register("fact_df", fact)
        con.execute("CREATE TABLE fact_budget AS SELECT * FROM fact_df")

    variants = pd.Series(log.supplier_map).reset_index()
    variants.columns = ["as typed", "unified as"]
    variants = variants.sort_values(["unified as", "as typed"])
    report = ["# Data quality log", "", "## Rows", "", *log.lines, "",
              f"Output: {len(fact)} rows, {fact['supplier'].nunique()} suppliers, "
              f"{fact['cost_centre_code'].nunique()} cost centres, 12 months.", "",
              f"Totals: budget R$ {fact['budget_brl'].sum():,.2f}, actual R$ {fact['actual_brl'].sum():,.2f}.", "",
              "## Supplier names unified", "", variants.to_markdown(index=False), "",
              "Validation: no missing or negative amounts, no unknown natures, no duplicates, every supplier matched."]
    (OUT / "quality.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"{len(fact)} rows -> {db_path.relative_to(ROOT)}; quality log in data/warehouse/quality.md")
    return fact


if __name__ == "__main__":
    run()
