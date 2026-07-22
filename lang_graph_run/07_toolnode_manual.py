"""W03 §十二 ToolNode：自己画图（不用 prebuilt）。

这就是 ReAct 的内部实现。看懂这张图 = 懂 90% LangGraph。
跑：python 07_toolnode_manual.py
"""
from langgraph.graph.message import MessagesState


from langgraph.prebuilt import ToolNode
from langgraph.graph import StateGraph, MessagesState, START, END
from langchain_core.tools import tool

from common import make_llm


@tool
def get_weather(city: str) -> str:
    """查天气"""
    return f"{city} 24度晴"


@tool
def calc(expr: str) -> str:
    """计算"""
    return str(eval(expr))


tools = [get_weather, calc]
tool_node = ToolNode(tools)
llm_with_tools = make_llm().bind_tools(tools)


def call_llm(state):
    return {"messages": [llm_with_tools.invoke(state["messages"])]}


def should_continue(state):
    last = state["messages"][-1]
    return "tools" if getattr(last, "tool_calls", None) else END


g = StateGraph[MessagesState, None, MessagesState, MessagesState](MessagesState)
g.add_node("llm", call_llm)
g.add_node("tools", tool_node)
g.add_edge(START, "llm")
g.add_conditional_edges("llm", should_continue, {"tools": "tools", END: END})
g.add_edge("tools", "llm")
agent = g.compile()

if __name__ == "__main__":
    result = agent.invoke({"messages": [{"role": "user",
                                          "content": "北京天气如何？1+2 等于几？"}]})
    for m in result["messages"]:
        print(m.type, ":", getattr(m, "content", ""))
