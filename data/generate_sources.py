"""Generate the messy source files this project starts from.

A fictional services unit of an insurer tracks its 2025 budget in three files
kept by three different teams, each in its own format:

* raw/orcamento_tecnologia_2025.xlsx  wide layout, one column per month, money
  stored as text ("R$ 12.345,67"), separate sheets for budget and actuals,
  subtotal rows mixed in with the data
* raw/operacoes_atendimento_2025.xlsx  long layout, Portuguese headers, month as
  "01/2025", amounts as strings with decimal commas
* raw/pessoal_2025.csv  semicolon CSV with English headers and amounts in
  thousands of reais

Supplier names are typed differently in each file ("MICROSOFT DO BRASIL LTDA",
"Microsoft Brasil", "microsoft"). All companies and numbers are made up.

    python data/generate_sources.py
"""
from __future__ import annotations

import random
from pathlib import Path

import pandas as pd

RAW = Path(__file__).parent / "raw"
MONTHS = list(range(1, 13))
MONTH_LABELS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]

# (directorate, cost centre, nature, supplier canonical name, typed variants, monthly budget in R$)
LINES = [
    ("Tecnologia", "CC-110 Infraestrutura", "OPEX", "Amazon Web Services", ["AMAZON AWS SERVICOS BRASIL LTDA", "AWS", "Amazon Web Services"], 1_150_000),
    ("Tecnologia", "CC-110 Infraestrutura", "OPEX", "Microsoft", ["MICROSOFT DO BRASIL LTDA", "Microsoft Brasil", "microsoft"], 620_000),
    ("Tecnologia", "CC-120 Sistemas", "OPEX", "Salesforce", ["SALESFORCE.COM BRASIL", "Salesforce"], 410_000),
    ("Tecnologia", "CC-120 Sistemas", "OPEX", "TOTVS", ["TOTVS S.A.", "Totvs"], 300_000),
    ("Tecnologia", "CC-130 Segurança da Informação", "OPEX", "Tempest Security", ["TEMPEST SECURITY INTELLIGENCE", "Tempest"], 240_000),
    ("Tecnologia", "CC-140 Projetos de TI", "CAPEX", "Dell", ["DELL COMPUTADORES DO BRASIL", "Dell"], 380_000),
    ("Tecnologia", "CC-140 Projetos de TI", "CAPEX", "Accenture", ["ACCENTURE DO BRASIL LTDA", "Accenture"], 520_000),
    ("Operações", "CC-210 Rede de Prestadores", "OPEX", "Rede Credenciada Sul", ["REDE CREDENCIADA SUL LTDA", "Rede Cred. Sul"], 1_350_000),
    ("Operações", "CC-210 Rede de Prestadores", "OPEX", "Rede Credenciada Sudeste", ["REDE CREDENCIADA SUDESTE", "Rede Cred Sudeste"], 1_900_000),
    ("Operações", "CC-220 Logística de Peças", "OPEX", "Loggi", ["LOGGI TECNOLOGIA LTDA", "Loggi"], 260_000),
    ("Operações", "CC-230 Frota", "CAPEX", "Localiza", ["LOCALIZA RENT A CAR S.A.", "Localiza"], 330_000),
    ("Atendimento", "CC-310 Central de Atendimento", "OPEX", "Atento", ["ATENTO BRASIL S.A.", "Atento"], 1_050_000),
    ("Atendimento", "CC-320 Canais Digitais", "OPEX", "Twilio", ["TWILIO INC", "Twilio"], 180_000),
    ("Atendimento", "CC-320 Canais Digitais", "OPEX", "Zendesk", ["ZENDESK BRASIL", "Zendesk"], 150_000),
]
HEADCOUNT = [  # directorate, cost centre, monthly payroll budget in R$
    ("Tecnologia", "CC-190 Pessoal Tecnologia", 1_600_000),
    ("Operações", "CC-290 Pessoal Operações", 1_250_000),
    ("Atendimento", "CC-390 Pessoal Atendimento", 900_000),
]


# The stories hidden in the data: (match on supplier or cost centre, months, shift in actual/budget, why).
# They are the answer key for the anomaly detector's evaluation (analysis/anomalies.py).
PLANTED = [
    ("Amazon Web Services", tuple(range(7, 13)), +0.35, "cloud bill jumps after a migration in July"),
    ("Rede Credenciada Sudeste", (1, 2, 12), +0.22, "seasonal peak of home-assistance calls"),
    ("Accenture", (10, 11, 12), -0.55, "project paused in Q4"),
    ("CC-190 Pessoal Tecnologia", tuple(range(5, 13)), +0.12, "hires ahead of plan"),
]


def actual_for(supplier: str, cost_centre: str, month: int, budget: float, rng: random.Random) -> float:
    """Actuals track the budget with noise, plus the PLANTED stories."""
    factor = rng.uniform(0.9, 1.06)
    for key, months, shift, _ in PLANTED:
        if key in (supplier, cost_centre) and month in months:
            factor += shift
    return round(budget * factor, 2)


def brl(value: float) -> str:
    text = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {text}"


def tech_file(rng: random.Random) -> None:
    budget_rows, actual_rows = [], []
    lines = [l for l in LINES if l[0] == "Tecnologia"]
    for cc in dict.fromkeys(l[1] for l in lines):
        cc_lines = [l for l in lines if l[1] == cc]
        b_total, a_total = [0.0] * 12, [0.0] * 12
        for _, _, nature, supplier, variants, monthly in cc_lines:
            b = [monthly * rng.uniform(0.95, 1.05) for _ in MONTHS]
            a = [actual_for(supplier, cc, m, b[m - 1], rng) for m in MONTHS]
            name = rng.choice(variants)
            budget_rows.append([cc, name, nature, *[brl(x) for x in b]])
            actual_rows.append([cc, name, nature, *[brl(x) for x in a]])
            b_total = [x + y for x, y in zip(b_total, b)]
            a_total = [x + y for x, y in zip(a_total, a)]
        budget_rows.append([f"TOTAL {cc.split()[0]}", "", "", *[brl(x) for x in b_total]])
        actual_rows.append([f"TOTAL {cc.split()[0]}", "", "", *[brl(x) for x in a_total]])
        budget_rows.append([""] * 15)
        actual_rows.append([""] * 15)
    columns = ["Centro de Custo", "Fornecedor", "Natureza", *[f"{m}/25" for m in MONTH_LABELS]]
    with pd.ExcelWriter(RAW / "orcamento_tecnologia_2025.xlsx") as writer:
        pd.DataFrame(budget_rows, columns=columns).to_excel(writer, sheet_name="Orçado", index=False)
        pd.DataFrame(actual_rows, columns=columns).to_excel(writer, sheet_name="Realizado", index=False)


def ops_file(rng: random.Random) -> None:
    rows = []
    for directorate, cc, nature, supplier, variants, monthly in LINES:
        if directorate == "Tecnologia":
            continue
        for m in MONTHS:
            b = monthly * rng.uniform(0.95, 1.05)
            a = actual_for(supplier, cc, m, b, rng)
            rows.append({
                "Diretoria": directorate.upper() if rng.random() < 0.3 else directorate,
                "Competência": f"{m:02d}/2025",
                "CC": cc.split()[0].replace("CC-", ""),
                "Descrição CC": " ".join(cc.split()[1:]),
                "Fornecedor": rng.choice(variants),
                "Tipo": nature.lower() if rng.random() < 0.2 else nature,
                "Orçado (R$)": f"{b:.2f}".replace(".", ","),
                "Realizado (R$)": f"{a:.2f}".replace(".", ","),
            })
    rng.shuffle(rows)
    pd.DataFrame(rows).to_excel(RAW / "operacoes_atendimento_2025.xlsx", index=False)


def payroll_file(rng: random.Random) -> None:
    rows = []
    for directorate, cc, monthly in HEADCOUNT:
        for m in MONTHS:
            b = monthly * rng.uniform(0.98, 1.02)
            a = actual_for("Folha", cc, m, b, rng)
            rows.append({"month": f"2025-{m:02d}", "directorate": directorate, "cost_center": cc,
                         "budget_k": round(b / 1000, 1), "actual_k": round(a / 1000, 1)})
    pd.DataFrame(rows).to_csv(RAW / "pessoal_2025.csv", sep=";", index=False)


def main(seed: int = 2025) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    tech_file(rng)
    ops_file(rng)
    payroll_file(rng)
    print(f"Source files written to {RAW}")


if __name__ == "__main__":
    main()
