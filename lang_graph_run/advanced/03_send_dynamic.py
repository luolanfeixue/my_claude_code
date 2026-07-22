"""W04 §三 Send API：动态 fan-out。

并行边数是写死的。如果运行时才知道要派多少个 worker，用 Send：
  return [Send("worker", {"task": t}) for t in subtasks]

Send(node_name, partial_state) 表示"派一个 worker 实例，初始 state 是这个"。
这是 Orchestrator-Workers 模式的官方实现。

跑：python advanced/03_send_dynamic.py
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from typing import TypedDict, Annotated
from operator import add
from langgraph.graph import StateGraph, START, END
from langgraph.types import Send


class State(TypedDict):
    goal: str
    tasks: list[str]
    results: Annotated[list[str], add]  # 多个 worker 各自 append


class WorkerState(TypedDict):
    task: str  # 每个 worker 实例只拿到自己负责的子任务


def orchestrator(s: State) -> dict:
    """教学版：固定拆 3 个子任务（实际可用 LLM 动态拆）."""
    tasks = [f"分析 {s['goal']} 的子任务 {i}" for i in range(1, 4)]
    return {"tasks": tasks}


def assign_workers(s: State) -> list[Send]:
    """关键：返回一个 list[Send]."""
    return [Send("worker", {"task": t}) for t in s["tasks"]]


def worker(s: WorkerState) -> dict:
    return {"results": [f"[完成] {s['task']}"]}


g = StateGraph(State)
g.add_node("orchestrator", orchestrator)
g.add_node("worker", worker)
g.add_node("join", lambda s: {})  # 空节点, 等所有 worker 汇合

g.add_edge(START, "orchestrator")
# conditional_edges 接 Send
g.add_conditional_edges("orchestrator", assign_workers, ["worker"])
g.add_edge("worker", "join")
g.add_edge("join", END)
app = g.compile()


if __name__ == "__main__":
    r = app.invoke({"goal": "构建客服 Agent", "tasks": [], "results": []})
    for line in r["results"]:
        print(line)
