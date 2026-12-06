"""The assistant loop, with Claude replaced by a scripted fake."""
from types import SimpleNamespace as NS

from chat.assistant import ask
from eval.run_eval import same_result
from chat.assistant import run_query


class FakeClient:
    def __init__(self, turns):
        self.turns, self.calls = list(turns), []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})  # snapshot
        return self.turns.pop(0)


def tool_use(sql, id_="t1"):
    return NS(stop_reason="tool_use", content=[NS(type="tool_use", id=id_, name="run_sql", input={"sql": sql})])


def final(text):
    return NS(stop_reason="end_turn", content=[NS(type="text", text=text)])


def test_runs_the_query_and_returns_the_rows_to_the_model():
    sql = "SELECT directorate, SUM(actual_brl) - SUM(budget_brl) AS v FROM fact_budget GROUP BY 1 ORDER BY v DESC LIMIT 1"
    client = FakeClient([tool_use(sql), final("Tecnologia estourou mais.")])
    answer = ask("Qual diretoria mais estourou?", client=client)
    assert answer.text == "Tecnologia estourou mais."
    assert answer.queries and answer.last_result.iloc[0]["directorate"] == "Tecnologia"
    tool_result = client.calls[1]["messages"][-1]["content"][0]
    assert "Tecnologia" in tool_result["content"] and not tool_result.get("is_error")


def test_a_blocked_query_goes_back_as_an_error_the_model_can_fix():
    client = FakeClient([tool_use("DROP TABLE fact_budget"),
                         tool_use("SELECT COUNT(*) AS n FROM fact_budget", "t2"),
                         final("São 204 linhas.")])
    answer = ask("Quantas linhas?", client=client)
    first_result = client.calls[1]["messages"][-1]["content"][0]
    assert first_result["is_error"] and "only SELECT" in first_result["content"]
    assert answer.last_result.iloc[0]["n"] == 204


def test_eval_ignores_extra_columns_but_not_wrong_numbers():
    want = run_query("SELECT SUM(actual_brl) AS actual FROM fact_budget WHERE nature = 'CAPEX'")
    richer = run_query("SELECT SUM(budget_brl) b, SUM(actual_brl) a FROM fact_budget WHERE nature = 'CAPEX'")
    wrong = run_query("SELECT SUM(actual_brl) a FROM fact_budget WHERE nature = 'OPEX'")
    assert same_result(richer, want)
    assert not same_result(wrong, want)
