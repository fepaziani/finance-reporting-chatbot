# Data quality log

## Rows

- `orcamento_tecnologia_2025.xlsx` / Orçado: 14 rows read, 3 blank and 4 subtotal rows dropped
  - subtotal CC-110 (Orçado): file 21,091,842.53 vs rebuilt 21,091,842.50 -> ok
  - subtotal CC-120 (Orçado): file 8,508,275.02 vs rebuilt 8,508,275.02 -> ok
  - subtotal CC-130 (Orçado): file 2,889,429.15 vs rebuilt 2,889,429.15 -> ok
  - subtotal CC-140 (Orçado): file 10,863,875.61 vs rebuilt 10,863,875.64 -> ok
- `orcamento_tecnologia_2025.xlsx` / Realizado: 14 rows read, 3 blank and 4 subtotal rows dropped
  - subtotal CC-110 (Realizado): file 23,140,390.75 vs rebuilt 23,140,390.75 -> ok
  - subtotal CC-120 (Realizado): file 8,380,100.91 vs rebuilt 8,380,100.91 -> ok
  - subtotal CC-130 (Realizado): file 2,819,050.62 vs rebuilt 2,819,050.62 -> ok
  - subtotal CC-140 (Realizado): file 9,871,055.02 vs rebuilt 9,871,055.02 -> ok
- `operacoes_atendimento_2025.xlsx`: 84 rows read
- `pessoal_2025.csv`: 36 rows read, amounts converted from R$ thousands

Output: 204 rows, 15 suppliers, 12 cost centres, 12 months.

Totals: budget R$ 150,790,743.39, actual R$ 152,922,940.49.

## Supplier names unified

| as typed                  | unified as               |
|:--------------------------|:-------------------------|
| ACCENTURE DO BRASIL LTDA  | Accenture                |
| AWS                       | Amazon Web Services      |
| ATENTO BRASIL S.A.        | Atento                   |
| Atento                    | Atento                   |
| Dell                      | Dell                     |
| LOCALIZA RENT A CAR S.A.  | Localiza                 |
| Localiza                  | Localiza                 |
| LOGGI TECNOLOGIA LTDA     | Loggi                    |
| Loggi                     | Loggi                    |
| MICROSOFT DO BRASIL LTDA  | Microsoft                |
| REDE CREDENCIADA SUDESTE  | Rede Credenciada Sudeste |
| Rede Cred Sudeste         | Rede Credenciada Sudeste |
| REDE CREDENCIADA SUL LTDA | Rede Credenciada Sul     |
| Rede Cred. Sul            | Rede Credenciada Sul     |
| Salesforce                | Salesforce               |
| Totvs                     | TOTVS                    |
| Tempest                   | Tempest Security         |
| TWILIO INC                | Twilio                   |
| Twilio                    | Twilio                   |
| ZENDESK BRASIL            | Zendesk                  |
| Zendesk                   | Zendesk                  |

Validation: no missing or negative amounts, no unknown natures, no duplicates, every supplier matched.
