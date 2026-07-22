"""W03 §十 Reducer：状态合并策略。

Annotated[T, reducer] 告诉 LangGraph 字段更新时怎么合并：
  - add_messages：消息列表追加 + 按 id 去重（消息字段标配）
  - add：列表拼接 / 整数累加

跑：python 05_reducer.py
"""
from typing import Annotated, TypedDict
from operator import add

from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langchain_core.messages import HumanMessage


class State(TypedDict):
    messages: Annotated[list, add_messages]  # 追加而不是覆盖，按 id 去重，懂消息的智能合并，合并的是HumanMessage
    counter: Annotated[int, add]            # 累加
    log: Annotated[list, add]               # 列表拼接，无脑拼接


def step(s):
    return {
        "messages": [HumanMessage(content=f"第 {s['counter']} 条消息")],
        "counter": 1,            # add reducer 会把它累加到原值
        "log": [f"step@{s['counter']}"],
    }


def cont(s):
    return "again" if s["counter"] < 3 else "done"


g = StateGraph(State)
g.add_node("step", step)
g.add_edge(START, "step")
g.add_conditional_edges("step", cont, {"again": "step", "done": END})
app = g.compile()

if __name__ == "__main__":
    r = app.invoke({"messages": [], "counter": 0, "log": []})
    print("counter:", r["counter"])          # 3
    print("log:", r["log"])      
    print("messages:", r["messages"])            # ['step@0', 'step@1', 'step@2']
    print("messages:", [m.content for m in r["messages"]])
