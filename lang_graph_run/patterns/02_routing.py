"""W03 §十三 实战 2：Routing（路由）。

图：START → classify → 条件边 → faq/tech/refund → END
LLM 做意图分类，再按标签路由到不同处理节点。
跑：python patterns/02_routing.py
"""
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from common import make_llm

llm = make_llm()


class State(TypedDict):
    msg: str
    label: str
    reply: str


def classify(s):
    r = llm.invoke(
        f"把下面用户消息分到 refund / tech / faq 三类之一，只回标签名（小写）。\n消息：{s['msg']}"
    )
    label = r.content.strip().lower()
    if "refund" in label:
        label = "refund"
    elif "tech" in label:
        label = "tech"
    else:
        label = "faq"
    return {"label": label}


def refund(s):
    return {"reply": f"已转给退款专员（原文：{s['msg']}）"}


def tech(s):
    return {"reply": f"已转给技术专员（原文：{s['msg']}）"}


def faq(s):
    return {"reply": "FAQ：请查官网"}


def route(s):
    return s["label"]


g = StateGraph(State)
g.add_node("classify", classify)
g.add_node("refund", refund)
g.add_node("tech", tech)
g.add_node("faq", faq)

g.add_edge(START, "classify")
g.add_conditional_edges("classify", route,
                        {"refund": "refund", "tech": "tech", "faq": "faq"})
for n in ["refund", "tech", "faq"]:
    g.add_edge(n, END)
app = g.compile()

if __name__ == "__main__":
    r = app.invoke({"msg": "我买的鞋坏了要退款", "label": "", "reply": ""})
    print(r)
