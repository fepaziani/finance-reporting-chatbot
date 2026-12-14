"""The agent loop, with Claude replaced by a scripted fake."""
from types import SimpleNamespace as NS

from chat.assistant import Session, ask, run_query
from chat.tools import TOOLS
from eval.run_eval import same_result
from tests.fakes import FakeClient, final, run_sql, tool_use


def test_runs_the_query_and_returns_the_rows_to_the_model():
    sql = "SELECT directorate, SUM(actual_brl) - SUM(budget_brl) AS v FROM fact_budget GROUP BY 1 ORDER BY v DESC LIMIT 1"
    client = FakeClient([run_sql(sql), final("Tecnologia estourou mais.")])
    answer = ask("Qual diretoria mais estourou?", client=client)
    assert answer.text == "Tecnologia estourou mais."
    assert answer.queries and answer.last_result.iloc[0]["directorate"] == "Tecnologia"
    tool_result = client.calls[1]["messages"][-1]["content"][0]
    assert "Tecnologia" in tool_result["content"] and not tool_result.get("is_error")


def test_a_blocked_query_goes_back_as_an_error_the_model_can_fix():
    client = FakeClient([run_sql("DROP TABLE fact_budget"),
                         run_sql("SELECT COUNT(*) AS n FROM fact_budget", "t2"),
                         final("São 204 linhas.")])
    answer = ask("Quantas linhas?", client=client)
    first_result = client.calls[1]["messages"][-1]["content"][0]
    assert first_result["is_error"] and "only SELECT" in first_result["content"]
    assert answer.last_result.iloc[0]["n"] == 204
    assert [s.ok for s in answer.steps] == [False, True]


def test_analysis_tools_run_and_bad_arguments_become_errors():
    client = FakeClient([tool_use("variance_drivers", {"by": "supplier", "top": 3}),
                         tool_use("forecast_year_end", {"as_of": 14, "by": "directorate"}, "t2"),
                         tool_use("forecast_year_end", {"as_of": 9, "by": "directorate"}, "t3"),
                         final("ok")])
    answer = ask("Por que estouramos e onde vamos fechar?", client=client)
    assert answer.steps[0].ok and answer.steps[0].rows == 3
    assert not answer.steps[1].ok and "as_of" in answer.steps[1].error
    assert set(answer.last_result["directorate"]) == {"Tecnologia", "Operações", "Atendimento"}


def test_make_chart_returns_a_chart_and_checks_its_columns():
    sql = "SELECT month, SUM(actual_brl) AS actual FROM fact_budget GROUP BY month ORDER BY month"
    client = FakeClient([tool_use("make_chart", {"sql": sql, "kind": "line", "x": "month", "y": ["nope"], "title": "t"}),
                         tool_use("make_chart", {"sql": sql, "kind": "line", "x": "month", "y": ["actual"],
                                                 "title": "Realizado por mês"}, "t2"),
                         final("Veja o gráfico.")])
    answer = ask("Mostra o realizado por mês", client=client)
    assert "nope" in answer.steps[0].error
    assert len(answer.charts) == 1 and len(answer.charts[0].data) == 12


def test_follow_up_questions_keep_the_conversation():
    client = FakeClient([run_sql("SELECT SUM(actual_brl) a FROM fact_budget WHERE nature = 'CAPEX'"), final("R$ X."),
                         run_sql("SELECT SUM(actual_brl) a FROM fact_budget WHERE nature = 'CAPEX' "
                                 "AND month >= DATE '2025-10-01'", "t2"), final("R$ Y no Q4.")])
    session = Session(client=client)
    session.ask("Quanto foi o CAPEX?")
    second = session.ask("E só no quarto trimestre?")
    sent = client.calls[2]["messages"]
    assert sent[0]["content"] == "Quanto foi o CAPEX?" and sent[-1]["content"] == "E só no quarto trimestre?"
    assert second.text == "R$ Y no Q4." and len(second.steps) == 1


def test_usage_is_counted_and_priced():
    client = FakeClient([run_sql("SELECT 1 AS one FROM fact_budget LIMIT 1"), final("1")])
    answer = ask("um", client=client, model="claude-opus-5-5")
    assert answer.usage.input_tokens == 200 and answer.usage.cache_read_tokens == 900
    assert answer.usage.cost_usd("claude-opus-5-5") > 0


def test_a_refusal_ends_the_turn_cleanly():
    client = FakeClient([NS(stop_reason="refusal", usage=None, content=[])])
    assert "declined" in ask("?", client=client).text


def test_request_settings():
    client = FakeClient([final("oi")])
    ask("oi", client=client)
    call = client.calls[0]
    assert call["fallbacks"] == "default" and call["cache_control"] == {"type": "ephemeral"}
    assert "tool_choice" not in call and "thinking" not in call
    for tool in TOOLS:
        assert tool["strict"] and tool["input_schema"]["additionalProperties"] is False
        props = tool["input_schema"]["properties"]
        assert all("minimum" not in p and "maxItems" not in p for p in props.values())


def test_eval_ignores_extra_columns_but_not_wrong_numbers():
    want = run_query("SELECT SUM(actual_brl) AS actual FROM fact_budget WHERE nature = 'CAPEX'")
    richer = run_query("SELECT SUM(budget_brl) b, SUM(actual_brl) a FROM fact_budget WHERE nature = 'CAPEX'")
    wrong = run_query("SELECT SUM(actual_brl) a FROM fact_budget WHERE nature = 'OPEX'")
    assert same_result(richer, want)
    assert not same_result(wrong, want)
