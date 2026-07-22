"""v6 - 历史压缩：在 v5 流式 Agent 基础上增加 compress_if_long 历史压缩功能。"""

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


# ---------------------------------------------------- history compression
def compress_if_long(messages, threshold=80_000):
    tokens = client.messages.count_tokens(
        model=MODEL, messages=messages
    ).input_tokens
    if tokens < threshold:
        return messages

    cut = int(len(messages) * 0.8)
    early, recent = messages[:cut], messages[cut:]

    summary = client.messages.create(
        model=MODEL, max_tokens=2048,
        messages=[{"role": "user",
                   "content": f"用 500 字总结以下对话历史：\n{early}"}],
        thinking={"type": "disabled"}
    )
    text = next(b.text for b in summary.content if b.type == "text")

    return [{"role": "user",
             "content": f"[历史摘要]\n{text}"}] + recent


# --------------------------------------------------------------- agent
messages = []


def agent_stream(user_msg):
    global messages
    messages.append({"role": "user", "content": user_msg})

    while True:
        # 历史压缩
        messages = compress_if_long(messages)

        print("\n[Assistant]: ", end="", flush=True)
        with client.messages.stream(
            model=MODEL, max_tokens=2048,
            system=SYSTEM, tools=TOOLS, messages=messages,
            thinking={"type": "disabled"}
        ) as stream:
            for event in stream:
                if event.type == "content_block_delta":
                    if event.delta.type == "text_delta":
                        print(event.delta.text, end="", flush=True)
            final = stream.get_final_message()
        print()

        messages.append({"role": "assistant", "content": final.content})
        if final.stop_reason == "end_turn":
            return

        tool_results = []
        for b in final.content:
            if b.type == "tool_use":
                print(f"\n[Tool Call]: {b.name}({b.input})")
                result = safe_run(b.name, b.input)
                print(f"[Tool Result]: {result}")
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": b.id,
                    "content": result
                })
        messages.append({"role": "user", "content": tool_results})


if __name__ == "__main__":
    print("Agent v6（历史压缩版）已启动，输入 quit 退出。")
    while True:
        user_input = input("\n[User]: ")
        if user_input.strip().lower() in ("quit", "exit", "q"):
            break
        agent_stream(user_input)
