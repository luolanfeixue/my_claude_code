"""
ToolUseContext - 工具控制平面的核心（s02a）
TrackedTool   - 工具执行运行时的跟踪结构（）
"""
from pathlib import Path


class ToolUseContext:
    """工具运行时能访问的共享环境。

    工具不再只拿到输入参数，还能拿到：
    - cwd: 当前工作目录（用于路径沙箱）
    - dangerous: 危险工具集合（需要人工审批）
    - messages: 当前消息列表
    - app_state: 应用状态
    - notifications: 通知队列
    - mcp_clients: MCP 外部工具客户端
    """

    def __init__(self, cwd=None, dangerous=None):
        self.cwd = cwd or str(Path.cwd())
        self.dangerous = dangerous or set()
        self.messages = []
        self.app_state = {}
        self.notifications = []
        self.mcp_clients = {}

        # 挂载管理器，供 run_tool 调用
        # s03: TodoWrite - 会话内计划
        self.todo_manager = None
        # s12: Task System - 持久化任务图
        self.task_manager = None
        # s13: Background Tasks - 后台任务
        self.background_manager = None
        # s15: Teammate - 持久队友
        self.teammate_manager = None
        # s16: Protocol - 团队协议
        self.protocol_manager = None
        # s17: Autonomous - 自治认领
        self.autonomous_manager = None
        # s05: Skills - 按需知识加载
        self.skill_registry = None
        # s08: Hook System - 在固定时机插入扩展行为
        self.hook_runner = None
        # s09: Memory System - 跨会话长期记忆
        self.memory_store = None
        # s19: MCP - 外部工具客户端管理
        self.mcp_manager = None

    def notify(self, msg):
        """工具执行过程中发送通知"""
        self.notifications.append(msg)


class TrackedTool:
    """跟踪单个工具的执行状态（）。

    状态流转: queued -> executing -> completed / yielded
    """

    def __init__(self, tool_use_block):
        self.id = tool_use_block.id
        self.name = tool_use_block.name
        self.input = tool_use_block.input
        self.status = "queued"  # queued / executing / completed / yielded
        self.result = None
        self.error = None

    def mark_executing(self):
        self.status = "executing"

    def mark_completed(self, result):
        self.status = "completed"
        self.result = result

    def mark_error(self, error):
        self.status = "completed"
        self.error = str(error)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "input": self.input,
            "result_preview": str(self.result)[:200] if self.result else None,
            "error": self.error,
        }
