"""W03 §十三 实战 4：Orchestrator-Workers（指挥者-工人）。

图：START → orchestrator → (Send 派发 N 个 worker) → END
orchestrator 用 LLM 把主题拆成 N 个子主题；每个子主题用 Send API 派一个 worker，
worker 各自写一段正文，用 reducer(add) 汇合。Send 是 LangGraph 的 fan-out 原语。

（W04 会详细讲 Send，这里先跑通最简版。）
跑：python patterns/04_orchestrator_workers.py
"""
from typing import Annotated, TypedDict
from operator import add
from langgraph.graph import StateGraph, START, END
from langgraph.types import Send

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from common import make_llm

llm = make_llm()


class State(TypedDict):
    topic: str
    subtopics: list
    sections: Annotated[list, add]   # 各 worker append 自己写的那段


class WorkerState(TypedDict):
    section: str   # 每个 worker 实例只拿到自己负责的子主题


def orchestrator(s):
    r = llm.invoke(f"把主题「{s['topic']}」拆成 3 个子主题，每行一个，只输出子主题名。")
    subs = [ln.strip() for ln in r.content.splitlines() if ln.strip()]
    return {"subtopics": subs[:3]}


def assign_workers(s):
    # 给每个子主题派一个 worker（Send 让每个 worker 拿到自己的 section）
    return [Send("worker", {"section": sub}) for sub in s["subtopics"]]


def worker(s: WorkerState):
    r = llm.invoke(f"就子主题「{s['section']}」写 2-3 句正文，只输出正文。")
    return {"sections": [f"## {s['section']}\n{r.content}"]}


g = StateGraph(State)
g.add_node("orchestrator", orchestrator)
g.add_node("worker", worker)
g.add_edge(START, "orchestrator")
g.add_conditional_edges("orchestrator", assign_workers, ["worker"])
g.add_edge("worker", END)
app = g.compile()

if __name__ == "__main__":
    r = app.invoke({"topic": "LangGraph 入门", "subtopics": [], "sections": []})
    print("\n\n".join(r["sections"]))
