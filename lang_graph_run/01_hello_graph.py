"""W03 §四 Hello Graph —— 最小 LangGraph。

一个节点 upper 把文本转大写。
跑：python 01_hello_graph.py  →  {'text': 'HELLO'}
"""
from typing import TypedDict
from langgraph.graph import StateGraph, START, END


class State(TypedDict):
    text: str


def upper(state: State) -> State:
    return {"text": state["text"].upper()}


graph = StateGraph(State)
graph.add_node("upper", upper)
graph.add_edge(START, "upper")
graph.add_edge("upper", END)

app = graph.compile()

if __name__ == "__main__":
    print(app.invoke({"text": "hello"}))  # {'text': 'HELLO'}
