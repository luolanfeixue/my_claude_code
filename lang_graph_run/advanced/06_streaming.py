"""W04 §六 Streaming：4 种模式。

| stream_mode | 输出                              | 用途                    |
|-------------|-----------------------------------|-------------------------|
| values      | 每步后完整 state                  | 看整体演变              |
| updates     | 每步只输出新增字段                | 节省带宽                |
| messages    | LLM token 级流式 + 工具调用       | 给前端打字效果          |
| debug       | 详细执行事件 (节点开始/结束/错误) | 调试                    |

多模式同时: stream_mode=["updates", "messages"]

跑：python advanced/06_streaming.py
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from typing import TypedDict, Annotated
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver
from langchain_core.messages import HumanMessage, AIMessage

from common import make_llm

llm = make_llm()


class State(TypedDict):
    messages: Annotated[list, lambda a, b: a + b]  # 简单拼接
    topic: str


def ask(s: State) -> dict:
    """调 LLM 回复."""
    r = llm.invoke(s["messages"])
    return {"messages": [r]}


g = StateGraph(State)
g.add_node("ask", ask)
g.add_edge(START, "ask")
g.add_edge("ask", END)
app = g.compile(checkpointer=MemorySaver())

config = {"configurable": {"thread_id": "s1"}}
input_data = {
    "messages": [HumanMessage(content="一句话介绍 Python")],
    "topic": "intro",
}


# ---------- 演示 1: values ----------
print("=" * 60)
print("演示 1: stream_mode='values' (每步完整 state)")
print("=" * 60)

for chunk in app.stream(input_data, config=config, stream_mode="values"):
    # values 模式: chunk 是完整 state
    msgs = chunk.get("messages", [])
    if msgs:
        last = msgs[-1]
        role = getattr(last, "type", "user")
        content = getattr(last, "content", "")
        if isinstance(content, list):
            content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
        print(f"  [{role}] {content[:80]}")


# ---------- 演示 2: updates ----------
print()
print("=" * 60)
print("演示 2: stream_mode='updates' (每步只输出新增)")
print("=" * 60)

config2 = {"configurable": {"thread_id": "s2"}}
for chunk in app.stream(input_data, config=config2, stream_mode="updates"):
    # updates 模式: chunk 是 {node_name: {field: new_value}}
    for node_name, delta in chunk.items():
        msgs = delta.get("messages", [])
        for m in msgs:
            role = getattr(m, "type", "user")
            content = getattr(m, "content", "")
            if isinstance(content, list):
                content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
            print(f"  [{node_name}] +{role}: {content[:80]}")


# ---------- 演示 3: messages (token 级) ----------
print()
print("=" * 60)
print("演示 3: stream_mode='messages' (LLM token 级流式)")
print("=" * 60)

config3 = {"configurable": {"thread_id": "s3"}}
for kind, chunk in app.stream(input_data, config=config3, stream_mode="messages"):
    # messages 模式: (kind, chunk)
    #   kind='AIMessageChunk' 时, chunk 是 token 片段
    if kind == "AIMessageChunk":
        content = chunk.content
        if isinstance(content, str):
            print(content, end="", flush=True)
        elif isinstance(content, list):
            for c in content:
                if isinstance(c, dict) and c.get("type") == "text":
                    print(c.get("text", ""), end="", flush=True)
    else:
        print(f"\n[{kind}] {chunk}")
print()


# ---------- 演示 4: debug ----------
print()
print("=" * 60)
print("演示 4: stream_mode='debug' (详细执行事件)")
print("=" * 60)

config4 = {"configurable": {"thread_id": "s4"}}
# debug 模式会输出大量事件, 这里只看前几条
count = 0
for event in app.stream(input_data, config=config4, stream_mode="debug"):
    print(f"  {event.get('type', '?')}: {event.get('payload', {}).get('name', '?')}")
    count += 1
    if count > 8:
        print(f"  ... (省略剩余事件)")
        break
