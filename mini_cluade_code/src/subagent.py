"""
s04: Subagents - 一次性子智能体

核心: 子智能体的价值不是"多一个模型实例"，而是"多一个干净上下文"。

设计要点:
  - 父智能体不共享 messages，子智能体从空 messages 开始
  - 子智能体只拿必要工具 (不允许继续派生子智能体)
  - max_turns 防止无限循环
  - 只把摘要返回给父智能体，中间过程不写回
  - 支持 fork 模式: 继承父智能体的 messages 再追加 prompt
"""
from anthropic import Anthropic


SUBAGENT_TOOLS = [
    {
        "name": "read_file",
        "description": "读取文件内容",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "limit": {"type": "integer"}
            },
            "required": ["path"]
        }
    },
    {
        "name": "run_shell",
        "description": "执行 shell 命令",
        "input_schema": {
            "type": "object",
            "properties": {"cmd": {"type": "string"}},
            "required": ["cmd"]
        }
    },
    {
        "name": "calculator",
        "description": "执行数学表达式",
        "input_schema": {
            "type": "object",
            "properties": {"expr": {"type": "string"}},
            "required": ["expr"]
        }
    },
    # 故意不包含 task / 写工具 - 子智能体不允许递归或修改父工作
]

# 子智能体专用工具名 (供 tools.py 路由)
SUBAGENT_TOOL_NAMES = {"read_file", "run_shell", "calculator"}


class SubagentRunner:
    """一次性子智能体执行器。

    每个 subagent:
      - 有自己的 messages
      - 只能使用 SUBAGENT_TOOLS
      - 最多跑 max_turns 轮
      - 最后返回摘要
    """

    def __init__(self, client=None, model="deepseek-v4-flash", max_turns=10):
        self.client = client or Anthropic(base_url="https://dashscope.aliyuncs.com/apps/anthropic")
        self.model = model
        self.max_turns = max_turns

    def run(self, prompt, parent_messages=None, run_tool_fn=None):
        """运行子智能体，返回摘要。

        parent_messages: 如果提供，则 fork (继承上下文)
        run_tool_fn: 工具执行函数 (run_tool from tools.py)
        """
        if parent_messages is not None:
            # fork: 继承父 messages
            sub_messages = list(parent_messages) + [{"role": "user", "content": prompt}]
        else:
            # 空白上下文
            sub_messages = [{"role": "user", "content": prompt}]

        return self._loop(sub_messages, run_tool_fn)

    def _loop(self, sub_messages, run_tool_fn):
        """子智能体自己的主循环。"""
        for turn in range(self.max_turns):
            r = self.client.messages.create(
                model=self.model,
                max_tokens=2048,
                system="你是一个专注的子智能体，负责完成一个具体子任务。请简洁回答。",
                tools=SUBAGENT_TOOLS,
                messages=sub_messages,
                thinking={"type": "disabled"}
            )
            sub_messages.append({"role": "assistant", "content": r.content})

            if r.stop_reason == "end_turn":
                # 提取最终文本作为摘要
                summary = "".join(b.text for b in r.content if hasattr(b, "text"))
                return summary or "(子智能体无文本输出)"

            # 处理 tool_use
            if run_tool_fn is None:
                return "(子智能体无工具执行器)"

            tool_results = []
            for b in r.content:
                if b.type == "tool_use":
                    env = run_tool_fn(b.name, b.input)
                    content = env["content"] if isinstance(env, dict) else str(env)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": b.id,
                        "content": content,
                    })
            sub_messages.append({"role": "user", "content": tool_results})

        return f"(子智能体达到最大轮数 {self.max_turns}，强制结束)"


def run_subagent(prompt, parent_messages=None, run_tool_fn=None,
                 client=None, model="deepseek-v4-flash", max_turns=10):
    """便捷函数: 启动一个子智能体并返回摘要。"""
    runner = SubagentRunner(client=client, model=model, max_turns=max_turns)
    return runner.run(prompt, parent_messages=parent_messages, run_tool_fn=run_tool_fn)


# 父智能体可用的 task 工具 schema
TASK_TOOL_SCHEMA = {
    "name": "task",
    "description": "派生一个一次性子智能体执行子任务，返回它的总结摘要（子智能体有独立上下文，结束后只回传摘要，不污染主对话）。用于探索性、局部性的大块工作，如调研代码、试错。不要用于需要长期反复接活的队友（用 spawn_teammate），也不要用于任务板上的持久任务管理（用 task_create 等）。",
    "input_schema": {
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "交给子智能体的完整任务描述；它默认看不到主对话，除非 fork=true"},
            "fork": {
                "type": "boolean",
                "description": "是否继承父智能体的上下文 (默认 false)",
                "default": False
            }
        },
        "required": ["prompt"]
    }
}
