"""
s03: TodoWrite - 会话内规划
让 agent 把当前会话里的计划外显出来，并且持续更新。

核心设计:
  - PlanItem: {content, status, activeForm}
  - 同一时间最多一个 in_progress
  - rounds_since_update 跟踪计划失活
  - render() 渲染为可读文本
"""


class TodoManager:
    """会话内轻量计划管理器。

    特点:
    - 纯内存，会话结束就没了
    - 整份重写比局部增删改更容易理解
    - 同一时间最多一个 in_progress，强制聚焦当前一步
    """

    def __init__(self):
        self.items = []
        self.rounds_since_update = 0

    def update(self, items: list) -> str:
        """模型整体重写当前计划。

        items: [{"content": "...", "status": "pending"|"in_progress"|"completed", "activeForm": "..."}]
        """
        validated = []
        in_progress_count = 0

        for item in items:
            status = item.get("status", "pending")
            if status == "in_progress":
                in_progress_count += 1
            validated.append({
                "content": item["content"],
                "status": status,
                "activeForm": item.get("activeForm", ""),
            })

        if in_progress_count > 1:
            raise ValueError("同一时间只能有一个 in_progress 条目")

        self.items = validated
        self.rounds_since_update = 0
        return self.render()

    def render(self) -> str:
        """渲染为可读文本。"""
        if not self.items:
            return "（当前没有计划）"

        lines = []
        for item in self.items:
            marker = {
                "pending": "[ ]",
                "in_progress": "[>]",
                "completed": "[x]",
            }[item["status"]]
            lines.append(f"{marker} {item['content']}")
        return "\n".join(lines)

    def tick(self):
        """每轮主循环调用一次，累计失活轮数。"""
        self.rounds_since_update += 1

    def should_remind(self) -> bool:
        """连续 3 轮没更新计划，应该提醒。"""
        return self.rounds_since_update >= 3

    def get_reminder(self) -> str:
        """获取提醒文本。"""
        return "<reminder>请更新当前计划再继续。</reminder>"


# 工具 schema
TODO_TOOL = {
    "name": "todo",
    "description": "整体重写当前会话的工作计划（传入完整清单，替换旧计划；每项含 content 和 status）。用于开始多步任务前列出步骤、或完成一步后标记进度时。不要用于跨会话的持久任务（用 task_create），也不要只传增量——必须传完整清单。",
    "input_schema": {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "description": "完整的计划清单，整体替换旧计划；每项是一个对象",
                "items": {
                    "type": "object",
                    "properties": {
                        "content": {"type": "string", "description": "这一步要做什么"},
                        "status": {
                            "type": "string",
                            "enum": ["pending", "in_progress", "completed"],
                            "description": "当前状态：pending 未开始 / in_progress 进行中 / completed 已完成"
                        },
                        "activeForm": {
                            "type": "string",
                            "description": "进行中的自然语言描述（可选）"
                        }
                    },
                    "required": ["content", "status"]
                }
            }
        },
        "required": ["items"]
    }
}
