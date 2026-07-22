import json
import httpx
from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

def _log_request(request: httpx.Request):
    """打印发往 API 的原始请求体（只看 body，不打 headers，避免泄漏 api_key）"""
    print("\n========== [HTTP 请求 body] ==========")
    print(f"{request.method} {request.url}")
    try:
        parsed = json.loads(request.content)
        print(json.dumps(parsed, ensure_ascii=False, indent=2))
    except Exception:
        print(request.content)
    print("=====================================\n", flush=True)

client = Anthropic(
    base_url="https://dashscope.aliyuncs.com/apps/anthropic",
    http_client=httpx.Client(
        event_hooks={"request": [_log_request]},
        timeout=600.0,  # LLM 调用可能较慢，给足超时（避免默认 5s 把请求卡死）
    ),
)
MODEL = "deepseek-v4-flash"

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

def agent(user_msg: str):
    messages = [{"role": "user", "content": user_msg}]
    while True:
        r = client.messages.create(
            model=MODEL, max_tokens=1024, tools=TOOLS, messages=messages,
            thinking={"type": "disabled"}
        )
        messages.append({"role": "assistant", "content": r.content})
        print(r.stop_reason)
        if r.stop_reason == "end_turn":
            return "".join(b.text for b in r.content if b.type == "text")
        elif r.stop_reason == "tool_use":
            tool_results = []
            for b in r.content:
                if b.type == "tool_use":
                    result = run_tool(b.name, b.input)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": b.id,
                        "content": result
                    })
            messages.append({"role": "user", "content": tool_results})

if __name__ == "__main__":
    print(agent("北京和上海各多少度？哪个更凉？"))
