"""v10 - 多步规划：在 v9 基础上增加 make_plan 工具和规划提示。"""

import json
import pathlib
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

PLAN_PROMPT = """
在执行任何工具之前，先用 1-5 步描述你的计划。
格式：
PLAN:
1. ...
2. ...
然后再开始动手。
"""

SYSTEM = SYSTEM + PLAN_PROMPT


# ---------------------------------------------------------------- trace
class Trace:
    def __init__(self, path="trace.jsonl"):
        self.path = pathlib.Path(path)

    def log(self, kind, payload):
        with self.path.open("a") as f:
            f.write(json.dumps(
                {"t": time.time(), "kind": kind, "data": payload},
                default=str,
            ) + "\n")


trace = Trace()


# --------------------------------------------------------------- budget
class Budget:
    def __init__(self, max_steps=20, max_cost_usd=1.0):
        self.steps, self.cost = 0, 0.0
        self.max_steps, self.max_cost = max_steps, max_cost_usd

    def add(self, usage):
        self.steps += 1
        # deepseek-v4-flash 价格示例（按 DashScope 实际定价调整）
        self.cost += (usage.input_tokens * 0.001 + usage.output_tokens * 0.002) / 1000
        if self.steps >= self.max_steps:
            raise RuntimeError(f"超步数限制 {self.max_steps}")
        if self.cost >= self.max_cost:
            raise RuntimeError(f"超预算 ${self.cost:.4f}（上限 ${self.max_cost:.2f}）")

    def report(self):
        return f"Steps: {self.steps}, Cost: ${self.cost:.4f}"


budget = Budget()


TOOLS = [
    {
        "name": "make_plan",
        "description": "制定执行计划，列出1-5个步骤",
        "input_schema": {
            "type": "object",
            "properties": {
                "steps": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "按顺序列出执行步骤"
                }
            },
            "required": ["steps"]
        }
    },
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
    {
        "name": "delete_file",
        "description": "删除指定路径的文件。这是一个危险操作，需要用户审批。",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"]
        }
    },
]


def run_tool(name, args):
    if name == "make_plan":
        return "计划已记录，请按计划执行"
    if name == "calculator":
        return str(eval(args["expr"]))  # demo 用 eval，生产别用
    if name == "get_weather":
        return f"{args['city']} 24度晴"
    if name == "delete_file":
        return f"已删除文件: {args['path']}"
    return f"unknown tool: {name}"


# ------------------------------------------------------- approval hook
DANGEROUS = {"delete_file", "send_shell", "send_email"}


def maybe_ask_human(name, args):
    if name in DANGEROUS:
        print(f"\n[审批] Agent 要执行: {name}({args})")
        ans = input("批准吗 (y/N): ").strip().lower()
        if ans != "y":
            return "USER_REJECTED: 用户拒绝执行"
    return None  # 没拦截


def safe_run(name, args, retries=2):
    rejection = maybe_ask_human(name, args)
    if rejection:
        return rejection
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

        trace.log("step_start", {
            "messages_count": len(messages),
            "user_msg": user_msg,
        })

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

        trace.log("llm_response", {
            "stop_reason": final.stop_reason,
            "usage": {
                "input_tokens": final.usage.input_tokens,
                "output_tokens": final.usage.output_tokens,
            },
        })

        # 成本控制
        try:
            budget.add(final.usage)
        except RuntimeError as e:
            print(f"\n[Budget]: {e}")
            break

        messages.append({"role": "assistant", "content": final.content})
        if final.stop_reason == "end_turn":
            break

        tool_results = []
        for b in final.content:
            if b.type == "tool_use":
                print(f"\n[Tool Call]: {b.name}({b.input})")
                result = safe_run(b.name, b.input)
                print(f"[Tool Result]: {result}")
                trace.log("tool_call", {
                    "name": b.name,
                    "input": b.input,
                    "result": str(result),
                })
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": b.id,
                    "content": result
                })
        messages.append({"role": "user", "content": tool_results})

    print(f"\n[Budget]: {budget.report()}")


if __name__ == "__main__":
    print("Agent v10（多步规划版）已启动，输入 quit 退出。")
    print("示例问题：请规划并计算 (999 + 888) * 777 的结果")
    while True:
        user_input = input("\n[User]: ")
        if user_input.strip().lower() in ("quit", "exit", "q"):
            break
        agent_stream(user_input)
