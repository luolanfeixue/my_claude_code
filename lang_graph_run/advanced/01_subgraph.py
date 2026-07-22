"""W04 §一 子图（Subgraph）：把图当节点。

主图里某一步本身就是另一张图。
状态自动按字段名映射——主图和子图共有的字段会传递。
如果字段名不同，用 input_keys/output_keys 显式映射。

跑：python advanced/01_subgraph.py
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from typing import TypedDict
from langgraph.graph import StateGraph, START, END


# ---------- 子图：研究小工 ----------

class ResearchState(TypedDict):
    question: str
    answer: str


def search_node(s: ResearchState) -> dict:
    """模拟一次搜索：把 question 简单回显成"搜索结果"."""
    return {"answer": f"[搜索结果] 关于「{s['question']}」: 一些事实材料"}


def summarize_node(s: ResearchState) -> dict:
    return {"answer": f"[摘要] {s['answer']}（已润色）"}


rg = StateGraph(ResearchState)
rg.add_node("search", search_node)
rg.add_node("summarize", summarize_node)
rg.add_edge(START, "search")
rg.add_edge("search", "summarize")
rg.add_edge("summarize", END)
research_subgraph = rg.compile()


# ---------- 主图：把子图当节点用 ----------

class MainState(TypedDict):
    question: str
    answer: str
    final: str


def polish_node(s: MainState) -> dict:
    return {"final": f"=== 最终输出 ===\n{s['answer']}"}


mg = StateGraph(MainState)
# 关键：add_node 接受一个已 compile 的图作为节点
mg.add_node("research", research_subgraph)
mg.add_node("polish", polish_node)
mg.add_edge(START, "research")
mg.add_edge("research", "polish")
mg.add_edge("polish", END)
main_app = mg.compile()


if __name__ == "__main__":
    r = main_app.invoke({"question": "什么是 LangGraph？", "answer": "", "final": ""})
    print(r["final"])
