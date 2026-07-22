"""W04 §五 Human-in-the-Loop：interrupt。

危险操作前暂停等人。
interrupt 抛出的信息会进入 __interrupt__ 字段，
上层拿到用户决定后用 Command(resume=...) 恢复。

没有 Checkpointer 就没有 interrupt——状态必须存得下才能暂停。

跑：python advanced/05_human_in_the_loop.py
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command
from langgraph.checkpoint.memory import MemorySaver


class State(TypedDict):
    amount: float
    action: str
    result: str


def check_node(s: State) -> dict:
    """模拟风控检查: 金额 > 500 触发审批."""
    if s["amount"] > 500:
        # 关键: interrupt 把待确认信息抛给上层, 图暂停
        decision = interrupt({
            "action": s["action"],
            "amount": s["amount"],
            "reason": "金额 > 500 需人工审批",
        })
        if decision == "approve":
            return {"result": f"✅ 已批准 {s['action']} {s['amount']} 元"}
        else:
            return {"result": f"❌ 已拒绝 {s['action']} {s['amount']} 元"}
    return {"result": f"✅ 自动批准 {s['action']} {s['amount']} 元"}


g = StateGraph(State)
g.add_node("check", check_node)
g.add_edge(START, "check")
g.add_edge("check", END)

app = g.compile(checkpointer=MemorySaver())


# ---------- 演示 1: 小额, 自动通过 ----------
print("=" * 60)
print("演示 1: 100 元, 自动通过, 不触发 interrupt")
print("=" * 60)

config = {"configurable": {"thread_id": "tx-1"}}
r = app.invoke({"amount": 100, "action": "退款", "result": ""}, config=config)
print(r["result"])


# ---------- 演示 2: 大额, 触发 interrupt ----------
print()
print("=" * 60)
print("演示 2: 800 元, 触发 interrupt")
print("=" * 60)

config2 = {"configurable": {"thread_id": "tx-2"}}
r1 = app.invoke({"amount": 800, "action": "退款", "result": ""}, config=config2)
print(f"第 1 次 invoke: result = {r1.get('result', '(等待审批)')}")
print(f"  __interrupt__ = {r1.get('__interrupt__', 'N/A')}")

# 拿到用户决定后恢复
print("\n用户决定: approve")
r2 = app.invoke(Command(resume="approve"), config=config2)
print(f"第 2 次 invoke: result = {r2['result']}")


# ---------- 演示 3: 大额, 用户拒绝 ----------
print()
print("=" * 60)
print("演示 3: 800 元, 用户拒绝")
print("=" * 60)

config3 = {"configurable": {"thread_id": "tx-3"}}
app.invoke({"amount": 800, "action": "退款", "result": ""}, config=config3)
r3 = app.invoke(Command(resume="reject"), config=config3)
print(f"result = {r3['result']}")
