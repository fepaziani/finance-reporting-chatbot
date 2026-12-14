"""A scripted stand-in for the Anthropic client, so the agent loop is tested without an API key."""
from types import SimpleNamespace as NS


class FakeClient:
    def __init__(self, turns):
        self.turns, self.calls = list(turns), []
        self.beta = NS(messages=self)

    def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})  # snapshot
        return self.turns.pop(0)


def usage(i=100, o=20, cw=0, cr=0):
    return NS(input_tokens=i, output_tokens=o, cache_creation_input_tokens=cw, cache_read_input_tokens=cr)


def tool_use(name, args, id_="t1"):
    return NS(stop_reason="tool_use", usage=usage(),
              content=[NS(type="tool_use", id=id_, name=name, input=args)])


def run_sql(sql, id_="t1"):
    return tool_use("run_sql", {"sql": sql, "purpose": "test"}, id_)


def final(text):
    return NS(stop_reason="end_turn", usage=usage(cr=900), content=[NS(type="text", text=text)])
