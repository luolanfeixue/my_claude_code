"""W03 §十三 实战 3：Parallelization（并行）。

图：START → en/ja/fr 三条并行边 → merge → END
同时跑 3 个翻译，用 reducer(add) 汇合结果。
跑：python patterns/03_parallelization.py
"""
from typing import Annotated, TypedDict
from operator import add
from langgraph.graph import StateGraph, START, END

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from common import make_llm

llm = make_llm()


class State(TypedDict):
    text: str
    parts: Annotated[list, add]   # 各翻译节点 append，默认 reducer 会覆盖，故用 add


def en(s):
    r = llm.invoke(f"把这句翻译成英文，只输出译文：{s['text']}")
    return {"parts": [f"EN: {r.content}"]}


def ja(s):
    r = llm.invoke(f"把这句翻译成日文，只输出译文：{s['text']}")
    return {"parts": [f"JA: {r.content}"]}


def fr(s):
    r = llm.invoke(f"把这句翻译成法文，只输出译文：{s['text']}")
    return {"parts": [f"FR: {r.content}"]}


def merge(s):
    return {"parts": ["=== 三语汇合 ==="]}


g = StateGraph(State)
g.add_node("en", en)
g.add_node("ja", ja)
g.add_node("fr", fr)
g.add_node("merge", merge)
# fan-out：从 START 各拉一条边到三个翻译节点 → 并行
g.add_edge(START, "en")
g.add_edge(START, "ja")
g.add_edge(START, "fr")
# fan-in：三个翻译都汇到 merge
g.add_edge("en", "merge")
g.add_edge("ja", "merge")
g.add_edge("fr", "merge")
g.add_edge("merge", END)
app = g.compile()

if __name__ == "__main__":
    r = app.invoke({"text": "今天天气真好", "parts": []})
    print("\n".join(r["parts"]))
