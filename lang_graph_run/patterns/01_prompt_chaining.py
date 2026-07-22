"""W03 §十三 实战 1：Prompt Chaining（顺序链）。

图：START → outline → write → polish → END
3 次 LLM 顺序调用，前一步输出喂给后一步。
跑：python patterns/01_prompt_chaining.py
"""
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from common import make_llm

llm = make_llm()


class State(TypedDict):
    topic: str
    outline: str
    article: str
    polished: str


def outline(s):
    r = llm.invoke(f"为主题「{s['topic']}」写一个三段式大纲，只输出大纲文本。")
    return {"outline": r.content}


def write(s):
    r = llm.invoke(f"基于以下大纲写出正文：\n{s['outline']}")
    return {"article": r.content}


def polish(s):
    r = llm.invoke(f"润色以下文章使其更流畅，只输出润色后的正文：\n{s['article']}")
    return {"polished": r.content}


g = StateGraph(State)
g.add_node("outline", outline)
g.add_node("write", write)
g.add_node("polish", polish)
g.add_edge(START, "outline")
g.add_edge("outline", "write")
g.add_edge("write", "polish")
g.add_edge("polish", END)
app = g.compile()

if __name__ == "__main__":
    r = app.invoke({"topic": "LangGraph 入门", "outline": "", "article": "", "polished": ""})
    print("=== 润色后 ===")
    print(r["polished"])
