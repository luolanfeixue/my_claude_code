"""W03 §七 实例 1：多节点顺序（outline → write）。

纯状态机，无 LLM。跑：python 02_sequential.py
"""
from typing import TypedDict
from langgraph.graph import StateGraph, START, END


class State(TypedDict):
    topic: str
    outline: str
    article: str


def make_outline(s):
    return {"outline": f"## {s['topic']}\n1. 引言\n2. 主体\n3. 结论"}


def write_article(s):
    return {"article": f"基于大纲写文章：\n{s['outline']}\n（正文略）"}


g = StateGraph(State)
g.add_node("outline", make_outline)
g.add_node("write", write_article)
g.add_edge(START, "outline")
g.add_edge("outline", "write")
g.add_edge("write", END)
app = g.compile()

if __name__ == "__main__":
    print(app.invoke({"topic": "LangGraph 入门", "outline": "", "article": ""}))
