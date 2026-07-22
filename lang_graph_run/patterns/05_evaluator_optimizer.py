"""W03 §十三 实战 5：Evaluator-Optimizer（评估-优化）。

图：gen → eval，eval 条件边：PASS → END，FAIL → gen（回炉重写）
一个简单的自我迭代循环。用 recursion_limit 防止模型死活不给 PASS 时无限循环。
跑：python patterns/05_evaluator_optimizer.py
"""
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from common import make_llm

llm = make_llm()


class State(TypedDict):
    task: str
    draft: str
    critique: str
    pass_: bool


def gen(s):
    prev = ""
    if s["draft"]:
        prev = f"上次草稿：\n{s['draft']}\n上次批评：\n{s['critique']}\n请据此改进。"
    r = llm.invoke(f"完成任务：{s['task']}\n{prev}\n请直接输出结果。")
    return {"draft": r.content}


def evaluate(s):
    r = llm.invoke(
        f"评估以下结果是否合格（任务：{s['task']}）。\n结果：\n{s['draft']}\n"
        f"如果合格，回 PASS；否则指出问题。"
    )
    content = r.content
    passed = "PASS" in content.upper()
    return {"critique": content, "pass_": passed}


def route(s):
    return "done" if s["pass_"] else "retry"


g = StateGraph(State)
g.add_node("gen", gen)
g.add_node("eval", evaluate)
g.add_edge(START, "gen")
g.add_edge("gen", "eval")
g.add_conditional_edges("eval", route, {"done": END, "retry": "gen"})
app = g.compile()

if __name__ == "__main__":
    r = app.invoke(
        {"task": "用一句话解释什么是状态机", "draft": "", "critique": "", "pass_": False},
        {"recursion_limit": 10},  # 防无限循环
    )
    print("=== 最终草稿 ===")
    print(r["draft"])
    print("=== 评估 ===")
    print(r["critique"])
