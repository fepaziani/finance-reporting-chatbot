"""Talk to the finance analyst in the terminal.

    python -m chat "Qual diretoria mais estourou o orçamento em 2025?"
    python -m chat            # a conversation; follow-up questions keep the context

Charts the analyst draws are saved under reports/chat/.
"""
import re
import sys
from pathlib import Path

from chat.assistant import Session

OUT = Path(__file__).resolve().parents[1] / "reports" / "chat"


def save_chart(chart) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    OUT.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8, 3.6))
    plot = chart.data.set_index(chart.x)[chart.y]
    plot.plot(kind=chart.kind, ax=ax)
    ax.set_title(chart.title, loc="left")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    path = OUT / (re.sub(r"[^a-z0-9]+", "-", chart.title.lower()).strip("-")[:60] + ".png")
    fig.savefig(path, dpi=140)
    plt.close(fig)
    return path


def show(session: Session, question: str) -> None:
    answer = session.ask(question)
    print(answer.text)
    for step in answer.steps:
        status = f"{step.rows} rows" if step.ok else f"error: {step.error}"
        print(f"\n  [{step.tool}] {step.sql or step.input}  ->  {status}")
    for chart in answer.charts:
        print(f"\n  chart: {save_chart(chart)}")
    cost = answer.usage.cost_usd(session.model)
    print(f"\n  tokens: {answer.usage.input_tokens} in, {answer.usage.output_tokens} out, "
          f"{answer.usage.cache_read_tokens} from cache" + (f"; about US$ {cost:.4f}" if cost else ""))
    print()


def main() -> None:
    session = Session()
    if len(sys.argv) > 1:
        show(session, " ".join(sys.argv[1:]))
        return
    print("Ask about the 2025 budget (empty line to quit).")
    while (question := input("> ").strip()):
        show(session, question)


if __name__ == "__main__":
    main()
