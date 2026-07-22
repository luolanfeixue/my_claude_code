import json
import time
from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()
client = Anthropic(base_url="https://dashscope.aliyuncs.com/apps/anthropic")
MODEL = "deepseek-v4-flash"

SYSTEM = """你是一个严谨的助理。规则：
1. 不知道答案就说不知道，不要瞎编。
2. 调工具前先告诉用户你要做什么。
3. 工具失败时换思路再试。
"""

TOOLS = [
    {
        "name": "calculator",
        "description": "执行数学表达式，例如 '1+2*3'",
        "input_schema": {
            "type": "object",
            "properties": {"expr": {"type": "string"}},
            "required": ["expr"]
        }
    },
    {
        "name": "get_weather",
        "description": "查天气",
        "input_schema": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"]
        }
    },
]

def run_tool(name, args):
    if name == "calculator":
        return str(eval(args["expr"]))  # demo 用 eval，生产别用
    if name == "get_weather":
        return f"{args['city']} 24度晴"
    return f"unknown tool: {name}"

def safe_run(name, args, retries=2):
    for i in range(retries + 1):
        try:
            return run_tool(name, args)
        except Exception as e:
            if i == retries:
                return f"ERROR: {e}"
            time.sleep(1.5 ** i)

def agent(user_msg: str):
    messages = [{"role": "user", "content": user_msg}]
    while True:
        r = client.messages.create(
            model=MODEL, max_tokens=1024, system=SYSTEM,
            tools=TOOLS, messages=messages,
            thinking={"type": "disabled"}
        )
        messages.append({"role": "assistant", "content": r.content})

        if r.stop_reason == "end_turn":
            return "".join(b.text for b in r.content if b.type == "text")

        tool_results = []
        for b in r.content:
            if b.type == "tool_use":
                result = safe_run(b.name, b.input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": b.id,
                    "content": result
                })
        messages.append({"role": "user", "content": tool_results})

if __name__ == "__main__":
    print(agent("999 * 888 是多少？"))
