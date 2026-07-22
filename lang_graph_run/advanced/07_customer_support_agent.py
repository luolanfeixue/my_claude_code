"""W04 §九 实战：客服 Agent。

把所有特性串起来:
  - 子图 (tool_loop 是 ReAct 子图)
  - 并行 (classify 后的条件分支独立)
  - Checkpointer (SqliteSaver 持久化)
  - interrupt (退款 > 500 需人工审批)
  - streaming (updates 模式看过程)

需求:
  - 用户来消息 → Agent 识别意图 → 走不同分支
  - 分支: FAQ / tool_loop / handoff_human
  - tool_loop 挂 3 个工具: get_order / refund / upgrade_vip
  - refund > 500 元触发 interrupt 人工审批
  - 对话历史持久化到 SQLite, 下次接着聊

跑：python advanced/07_customer_support_agent.py
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import os
import sqlite3
import re
from typing import TypedDict, Annotated, Literal
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.prebuilt import ToolNode
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage, SystemMessage
from langchain_core.tools import tool

from common import make_llm

llm = make_llm()


# ---------- 1. 状态设计 ----------

class State(TypedDict):
    messages: Annotated[list, lambda a, b: a + b]
    intent: str          # "faq" / "tool" / "human"
    user_id: str
    pending_refund: dict # {"order_id": ..., "amount": ...}


# ---------- 2. 工具定义 (3 个) ----------

@tool
def get_order(order_id: str) -> str:
    """查订单状态."""
    # 教学 mock: 真实系统应查订单库
    mock_db = {
        "001": "已发货, 顺丰 SF1234567890",
        "002": "已签收, 2024-01-15",
        "003": "退款处理中",
    }
    return mock_db.get(order_id, f"订单 {order_id} 不存在")


@tool
def refund(order_id: str, amount: float) -> str:
    """申请退款. amount > 500 触发人工审批."""
    if amount > 500:
        # 关键: interrupt 让图暂停, 等用户决定
        decision = interrupt({
            "action": "refund_high",
            "order_id": order_id,
            "amount": amount,
            "reason": "金额 > 500 需人工审批",
        })
        if decision != "approve":
            return f"退款被用户拒绝 (order={order_id}, amount={amount})"
    return f"已退款 order={order_id} {amount} 元"


@tool
def upgrade_vip(user_id: str) -> str:
    """升级用户到 VIP."""
    return f"用户 {user_id} 已升级 VIP"


tools = [get_order, refund, upgrade_vip]
llm_with_tools = llm.bind_tools(tools)
tool_node = ToolNode(tools)


# ---------- 3. 子图: tool_loop (ReAct 模式) ----------

def tool_loop_llm(s: State) -> dict:
    """调 LLM 决定调哪个工具."""
    r = llm_with_tools.invoke(
        [SystemMessage(content="你是客服助手, 可用工具: get_order/refund/upgrade_vip")] +
        s["messages"]
    )
    return {"messages": [r]}


def tool_loop_should_continue(s: State) -> Literal["tools", END.__class__.__base__]:
    """看 LLM 是否要调工具."""
    last = s["messages"][-1]
    if hasattr(last, "tool_calls") and last.tool_calls:
        return "tools"
    return END


tool_loop_g = StateGraph(State)
tool_loop_g.add_node("llm", tool_loop_llm)
tool_loop_g.add_node("tools", tool_node)
tool_loop_g.add_edge(START, "llm")
tool_loop_g.add_conditional_edges("llm", tool_loop_should_continue, ["tools", END])
tool_loop_g.add_edge("tools", "llm")
tool_loop_subgraph = tool_loop_g.compile()


# ---------- 4. 路由节点 ----------

def classify(s: State) -> dict:
    """识别用户意图. 教学版用关键词, 实际用 LLM."""
    last_user = ""
    for m in reversed(s["messages"]):
        if isinstance(m, HumanMessage):
            last_user = m.content if isinstance(m.content, str) else str(m.content)
            break

    text = last_user.lower()
    # 简单关键词分类
    if any(w in text for w in ["客服", "人工", "投诉", "复杂"]):
        intent = "human"
    elif any(w in text for w in ["订单", "退款", "升级", "vip", "查"]):
        intent = "tool"
    else:
        intent = "faq"
    return {"intent": intent}


def route_by_intent(s: State) -> str:
    return s["intent"]


def faq_node(s: State) -> dict:
    """FAQ 分支: 调 LLM 答通用问题 (教学版无 RAG)."""
    r = llm.invoke(
        [SystemMessage(content="你是客服 FAQ 助手, 简洁回答用户问题.")] +
        s["messages"]
    )
    return {"messages": [r]}


def handoff_human(s: State) -> dict:
    """转人工分支."""
    return {"messages": [AIMessage(content="您的请求已转接人工客服, 请稍候...")]}


# ---------- 5. 主图组装 ----------

main_g = StateGraph(State)
main_g.add_node("classify", classify)
main_g.add_node("faq", faq_node)
main_g.add_node("tool_loop", tool_loop_subgraph)  # 子图作节点
main_g.add_node("handoff", handoff_human)

main_g.add_edge(START, "classify")
main_g.add_conditional_edges(
    "classify", route_by_intent,
    {"faq": "faq", "tool": "tool_loop", "human": "handoff"},
)
main_g.add_edge("faq", END)
main_g.add_edge("tool_loop", END)
main_g.add_edge("handoff", END)


# ---------- 6. 编译 + 持久化 ----------

db_path = "/tmp/customer_support.db"
if os.path.exists(db_path):
    os.remove(db_path)
conn = sqlite3.connect(db_path, check_same_thread=False)
app = main_g.compile(checkpointer=SqliteSaver(conn))


# ---------- 7. 演示: 三种典型对话 ----------

def chat(user_id: str, message: str, config: dict, resume: str = None) -> dict:
    """一次对话. 第一次 invoke 初始消息, 之后用 Command(resume=...) 续."""
    if resume is not None:
        return app.invoke(Command(resume=resume), config=config)
    return app.invoke({
        "messages": [HumanMessage(content=message)],
        "intent": "",
        "user_id": user_id,
        "pending_refund": {},
    }, config=config)


def show_last(result: dict):
    """打印最后一次 AI 回复."""
    msgs = result.get("messages", [])
    for m in reversed(msgs):
        if isinstance(m, AIMessage):
            content = m.content
            if isinstance(content, list):
                content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
            print(f"  🤖 {content[:200]}")
            return
    # 可能在 interrupt 中
    if "__interrupt__" in result:
        print(f"  ⏸ 等待审批: {result['__interrupt__']}")


# ---------- 演示 1: FAQ 分支 ----------
print("=" * 60)
print("演示 1: FAQ 分支 (问通用问题)")
print("=" * 60)

cfg_faq = {"configurable": {"thread_id": "user-42"}}
r = chat("u42", "你们的营业时间是什么时候？", cfg_faq)
print(f"intent = {r.get('intent', '?')}")
show_last(r)


# ---------- 演示 2: tool 分支 (查订单) ----------
print()
print("=" * 60)
print("演示 2: tool 分支 - 查订单 (100 元, 不触发审批)")
print("=" * 60)

cfg_order = {"configurable": {"thread_id": "user-99"}}
r = chat("u99", "查一下订单 001 的状态", cfg_order)
print(f"intent = {r.get('intent', '?')}")
# stream 一下看 tool 调用过程
print("(streaming:)")
for chunk in app.stream(
    {"messages": [HumanMessage(content="查订单 001")],
     "intent": "", "user_id": "u99", "pending_refund": {}},
    config=cfg_order, stream_mode="updates",
):
    for node, delta in chunk.items():
        msgs = delta.get("messages", [])
        for m in msgs:
            if isinstance(m, AIMessage) and getattr(m, "tool_calls", None):
                for tc in m.tool_calls:
                    print(f"  [{node}] tool_call: {tc['name']}({tc['args']})")
            elif isinstance(m, ToolMessage):
                print(f"  [{node}] tool_result: {m.content[:100]}")
            elif isinstance(m, AIMessage) and m.content:
                content = m.content if isinstance(m.content, str) else str(m.content)
                print(f"  [{node}] final: {content[:100]}")


# ---------- 演示 3: tool 分支 (退款 > 500 触发 interrupt) ----------
print()
print("=" * 60)
print("演示 3: tool 分支 - 退款 800 元 (触发 interrupt)")
print("=" * 60)

cfg_refund = {"configurable": {"thread_id": "user-100"}}
r1 = chat("u100", "我要退款 800 元, 订单号 002", cfg_refund)
print(f"第 1 次 invoke: intent={r1.get('intent', '?')}")
if "__interrupt__" in r1:
    interrupt_payload = r1["__interrupt__"][0].value
    print(f"  ⏸ interrupt: action={interrupt_payload.get('action')}, amount={interrupt_payload.get('amount')}")

# 人工审批通过
r2 = chat("u100", "", cfg_refund, resume="approve")
show_last(r2)


# ---------- 演示 4: 持久化 - 同一 thread_id 接着聊 ----------
print()
print("=" * 60)
print("演示 4: 持久化 - 同一 thread_id 接着聊")
print("=" * 60)

# 演示 1 已经创建了 user-42 的 thread, 继续问
# 因为 input 没指定 messages, 用 None (从 checkpoint 继续)
try:
    r_continue = app.invoke(
        Command(resume=None),  # 没有 interrupt, resume 无效
        config=cfg_faq,
    )
except Exception as e:
    # 用新消息接着聊
    cfg_faq2 = {"configurable": {"thread_id": "user-42"}}
    # 新一轮 input, 会接到上一轮历史
    r_new = app.invoke({
        "messages": [HumanMessage(content="那退款怎么操作？")],
        "intent": "", "user_id": "u42", "pending_refund": {},
    }, config=cfg_faq2)
    print("user-42 第 2 轮:")
    show_last(r_new)

conn.close()
print()
print(f"SQLite 持久化文件: {db_path} ({os.path.getsize(db_path)} bytes)")
