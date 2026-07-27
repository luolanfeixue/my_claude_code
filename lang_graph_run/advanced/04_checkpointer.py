"""W04 §四 Checkpointer：持久化与时间旅行。

默认 Graph 跑完 state 就丢。加 Checkpointer 后每一步都存盘，能恢复、能回放。

3 种 checkpointer:
  - MemorySaver  开发用, 内存
  - SqliteSaver   本地持久化
  - PostgresSaver 生产

时间旅行:
  for snap in app.get_state_history(config): ...
  app.invoke(None, config=target.config)  # 从某一步重跑

跑：python advanced/04_checkpointer.py
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import sqlite3
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver


class State(TypedDict):
    n: int
    log: list[str]


def step_a(s: State) -> dict:
    return {"n": s["n"] + 1, "log": [f"a: n -> {s['n']+1}"]}


def step_b(s: State) -> dict:
    return {"n": s["n"] * 2, "log": [f"b: n -> {s['n']*2}"]}


def step_c(s: State) -> dict:
    return {"n": s["n"] + 100, "log": [f"c: n -> {s['n']+100}"]}


g = StateGraph(State)
g.add_node("a", step_a)
g.add_node("b", step_b)
g.add_node("c", step_c)
g.add_edge(START, "a")
g.add_edge("a", "b")
g.add_edge("b", "c")
g.add_edge("c", END)


# ---------- 演示 1: MemorySaver ----------
print("=" * 60)
print("演示 1: MemorySaver (内存, 进程退出就丢)")
print("=" * 60)

mem_app = g.compile(checkpointer=MemorySaver())
config = {"configurable": {"thread_id": "user-1"}}

# 第 1 次跑
r1 = mem_app.invoke({"n": 1, "log": []}, config=config)
print(f"第 1 次: n={r1['n']}, log={r1['log']}")

# 同一 thread_id 再跑, n 会接着上次的 101 (n=1+1=2, *2=4, +100=104)
# 实际: 第二次 invoke 没有指定初始 n, 用 default 1
# 教学版: 第二次用一个新输入, 看是不是接着上次的 final
r2 = mem_app.invoke({"n": 0, "log": []}, config=config)
print(f"第 2 次: n={r2['n']}, log={r2['log']}")


# ---------- 演示 2: SqliteSaver (持久化到本地) ----------
print()
print("=" * 60)
print("演示 2: SqliteSaver (持久化到本地 .db 文件)")
print("=" * 60)

db_path = "/tmp/w04_checkpoint.db"
import os
if os.path.exists(db_path):
    os.remove(db_path)

conn = sqlite3.connect(db_path, check_same_thread=False)
sql_app = g.compile(checkpointer=SqliteSaver(conn))

cfg2 = {"configurable": {"thread_id": "user-2"}}
sql_app.invoke({"n": 5, "log": []}, config=cfg2)
print("第 1 次 invoke 完成")

# 看历史: 列出所有 checkpoint
print("\ncheckpoint 历史 (从新到旧):")
for i, snap in enumerate(sql_app.get_state_history(cfg2)):
    # 跳过根 checkpoint (还没跑任何节点, values 里没有 n 这个 key)
    if "n" not in snap.values:
        continue
    cp_id = snap.config["configurable"].get("checkpoint_id", "N/A")
    print(f"  [{i}] {cp_id[:20]}... -> n={snap.values['n']}, log={snap.values['log']}")

# 时间旅行: 回到第 0 个 checkpoint
print("\n时间旅行: 回到第 0 个 checkpoint (即 step_a 之前)")
history = list(sql_app.get_state_history(cfg2))
if len(history) > 1:
    target = history[1]  # 倒数第二个: step_b 之后
    print(f"  目标状态: n={target.values['n']}, log={target.values['log']}")
    # 注入 None + 旧 config, 让图从那一步继续
    # （这里只演示读历史, 不实际重跑, 因为我们的 step_b 内部依赖 s['n'] 状态）


# ---------- 演示 3: 时间旅行 + 重跑 ----------
print()
print("=" * 60)
print("演示 3: 时间旅行 - 改 state 后重跑")
print("=" * 60)

# 注入一个不存在的值, 模拟"修改历史"
r_modified = sql_app.invoke({"n": 999, "log": ["⚠ 手工修改"]}, config=cfg2)
print(f"修改后: n={r_modified['n']}, log={r_modified['log']}")

conn.close()
print(f"\nSQLite 存在: {os.path.exists(db_path)}")
print(f"大小: {os.path.getsize(db_path)} bytes")
