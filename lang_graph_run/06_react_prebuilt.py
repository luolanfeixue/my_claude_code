"""W03 §十一 ReAct Agent 模板（开箱即用 create_react_agent）。

3 行配工具，Agent 就有了。这是日常最常用的捷径。
跑：python 06_react_prebuilt.py
"""
from langchain.agents import create_agent
from langchain_core.tools import tool

from common import make_llm


@tool
def get_weather(city: str) -> str:
    """查天气"""
    return f"{city} 24度晴"


@tool
def calc(expr: str) -> str:
    """计算数学表达式，例如 '1+2*3'"""
    return str(eval(expr))  # demo 用 eval，生产别用


llm = make_llm()
agent = create_agent(llm, tools=[get_weather, calc])

if __name__ == "__main__":
    result = agent.invoke({"messages": [{"role": "user",
                                         "content": "北京天气如何？1+2 等于几？"}]})
    for m in result["messages"]:
        print(m.type, ":", m.content)
