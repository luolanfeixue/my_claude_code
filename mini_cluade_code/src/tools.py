"""
工具集 - s02 (ToolSpec + Dispatch) +  (ToolUseContext) + s02b (并发分批)

变更点:
  - safe_path(): 路径沙箱，防止逃逸工作区
  - is_concurrency_safe(): 判断工具能否并发执行
  - partition_tool_calls(): 按并发安全性分批
  - run_tool() 现在接收 ToolUseContext 作为第二参数
  - ToolResultEnvelope: 结构化返回值
"""
import os
import subprocess
from pathlib import Path

from .todo import TodoManager, TODO_TOOL
from .task import TaskManager, TASK_TOOLS
from .background import BackgroundManager, BACKGROUND_TOOLS
from .subagent import TASK_TOOL_SCHEMA
from .teammate import TEAMMATE_TOOLS
from .protocol import PROTOCOL_TOOLS
from .autonomous import AUTONOMOUS_TOOLS
from .skill import SKILL_TOOLS
from .memory import MEMORY_TOOLS


# ---------------------------------------------------------------------------
# ToolSpec - 给模型看的工具定义 (s02 + s03 + s12 + s13)
# ---------------------------------------------------------------------------

TOOLS = [
    {
        "name": "calculator",
        "description": "计算一个数学表达式并返回结果字符串（如 '1+2*3' 返回 '5'）。用于用户要求算术计算时。不要用于读写文件（用 read_file/write_file）、执行命令（用 run_shell），也不要传入需要变量或函数定义的复杂代码。",
        "input_schema": {
            "type": "object",
            "properties": {"expr": {"type": "string", "description": "要计算的数学表达式，如 '1+2*3'；只传纯算术算式"}},
            "required": ["expr"]
        }
    },
    {
        "name": "read_file",
        "description": "读取工作区内一个文本文件的内容（路径限制在工作区内，越界会报错；最多返回 50000 字符，可用 limit 限制行数）。用于需要查看文件内容时。不要用于写入或修改文件（用 write_file）、执行命令（用 run_shell）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径，相对工作区根目录；不允许越出工作区"},
                "limit": {"type": "integer", "description": "读取行数上限（可选）；不填则读全部，仍受 50000 字符截断"}
            },
            "required": ["path"]
        }
    },
    {
        "name": "write_file",
        "description": "把内容整体写入工作区内的一个文件（覆盖原内容，父目录不存在时自动创建；路径限制在工作区内）。用于创建新文件或整体重写文件时。不要用于读取文件（用 read_file），也不要在只想改一小处时盲目重写整个文件。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径，相对工作区根目录；不允许越出工作区"},
                "content": {"type": "string", "description": "要写入的完整文件内容（会覆盖原有内容）"}
            },
            "required": ["path", "content"]
        }
    },
    {
        "name": "run_shell",
        "description": "在工作区内同步执行一条 shell 命令并返回 stdout+stderr（30 秒超时）。用于需要立即拿到结果的短命令，如列目录、跑测试。不要用于耗时可能超过 30 秒的长任务（用 background_run）、读写文件内容（用 read_file/write_file）。",
        "input_schema": {
            "type": "object",
            "properties": {"cmd": {"type": "string", "description": "要执行的 shell 命令，如 'ls -la'；须在 30 秒内结束"}},
            "required": ["cmd"]
        }
    },
    # s03: TodoWrite
    TODO_TOOL,
    # s12: Task System
    *TASK_TOOLS,
    # s13: Background Tasks
    *BACKGROUND_TOOLS,
    # s04: Subagent
    TASK_TOOL_SCHEMA,
    # s15: Teammate
    *TEAMMATE_TOOLS,
    # s16: Protocol
    *PROTOCOL_TOOLS,
    # s17: Autonomous
    *AUTONOMOUS_TOOLS,
    # s05: Skills
    *SKILL_TOOLS,
    # s09: Memory
    *MEMORY_TOOLS,
]


# ---------------------------------------------------------------------------
# safe_path - 路径沙箱 (s02)
# ---------------------------------------------------------------------------

def safe_path(p: str, cwd: str = None) -> Path:
    """将用户提供的路径解析到工作区内，防止逃逸。"""
    base = Path(cwd).resolve() if cwd else Path.cwd()
    path = (base / p).resolve()
    if not path.is_relative_to(base):
        raise ValueError(f"路径逃逸工作区: {p} (base={base})")
    return path


# ---------------------------------------------------------------------------
# is_concurrency_safe - 并发安全性判断 (s02b)
# ---------------------------------------------------------------------------

CONCURRENCY_SAFE_TOOLS = {"calculator", "read_file"}

def is_concurrency_safe(tool_name: str) -> bool:
    """只读工具可以并发执行，写操作必须串行。"""
    return tool_name in CONCURRENCY_SAFE_TOOLS


# ---------------------------------------------------------------------------
# partition_tool_calls - 按并发安全性分批 (s02b)
# ---------------------------------------------------------------------------

def partition_tool_calls(tool_blocks):
    """将 tool_use 块按并发安全性分批。

    连续的 safe 工具合并为一个并发批次；
    每个 unsafe 工具独占一个串行批次。
    保持原始顺序不变。

    返回: [{"is_concurrency_safe": bool, "blocks": [...]}]
    """
    batches = []
    current_safe_batch = []

    for b in tool_blocks:
        if is_concurrency_safe(b.name):
            current_safe_batch.append(b)
        else:
            if current_safe_batch:
                batches.append({"is_concurrency_safe": True, "blocks": current_safe_batch})
                current_safe_batch = []
            batches.append({"is_concurrency_safe": False, "blocks": [b]})

    if current_safe_batch:
        batches.append({"is_concurrency_safe": True, "blocks": current_safe_batch})

    return batches


# ---------------------------------------------------------------------------
# ToolResultEnvelope - 结构化返回值 ()
# ---------------------------------------------------------------------------

def make_result(ok=True, content="", is_error=False, attachments=None):
    """把工具返回值包装成结构化 envelope。"""
    return {
        "ok": ok,
        "content": content,
        "is_error": is_error,
        "attachments": attachments or [],
    }


# ---------------------------------------------------------------------------
# run_tool - 工具执行入口，现在接收 ToolUseContext ()
# ---------------------------------------------------------------------------

def run_tool(name, args, ctx=None):
    """执行工具，返回 ToolResultEnvelope 或字符串。

    ctx: ToolUseContext 实例，提供 cwd 等共享环境。
         如果为 None，退化为无沙箱模式（向后兼容）。
    """
    cwd = ctx.cwd if ctx else None

    # s19: MCP 工具优先路由 (mcp__{srv}__{tool})
    if ctx and getattr(ctx, "mcp_manager", None) and ctx.mcp_manager.is_mcp_tool(name):
        envelope = ctx.mcp_manager.call(name, args)
        return make_result(
            content=envelope.get("content", ""),
            is_error=envelope.get("is_error", False),
        )

    try:
        if name == "calculator":
            result = str(eval(args["expr"]))
            return make_result(content=result)

        if name == "read_file":
            path = safe_path(args["path"], cwd)
            text = path.read_text(encoding="utf-8")
            lines = text.splitlines()
            limit = args.get("limit")
            if limit and limit < len(lines):
                lines = lines[:limit]
            content = "\n".join(lines)[:50000]
            return make_result(content=content)

        if name == "write_file":
            path = safe_path(args["path"], cwd)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(args["content"], encoding="utf-8")
            return make_result(content=f"已写入 {args['path']}")

        if name == "run_shell":
            result = subprocess.run(
                args["cmd"], shell=True, capture_output=True,
                text=True, timeout=30, cwd=cwd
            )
            output = result.stdout + result.stderr
            return make_result(content=output)

        # s03: TodoWrite
        if name == "todo":
            if ctx and hasattr(ctx, "todo_manager"):
                result = ctx.todo_manager.update(args["items"])
                return make_result(content=result)
            return make_result(ok=False, is_error=True, content="TodoManager 未初始化")

        # s12: Task System
        if name == "task_create":
            if ctx and hasattr(ctx, "task_manager"):
                task = ctx.task_manager.create(
                    subject=args["subject"],
                    description=args.get("description", ""),
                    owner=args.get("owner", ""),
                )
                return make_result(content=f"已创建任务 #{task['id']}: {task['subject']}")
            return make_result(ok=False, is_error=True, content="TaskManager 未初始化")

        if name == "task_update":
            if ctx and hasattr(ctx, "task_manager"):
                fields = {}
                for key in ("subject", "description", "status", "owner"):
                    if key in args:
                        fields[key] = args[key]
                task = ctx.task_manager.update(args["task_id"], **fields)
                return make_result(content=f"已更新任务 #{task['id']}")
            return make_result(ok=False, is_error=True, content="TaskManager 未初始化")

        if name == "task_get":
            if ctx and hasattr(ctx, "task_manager"):
                task = ctx.task_manager.get(args["task_id"])
                return make_result(content=str(task))
            return make_result(ok=False, is_error=True, content="TaskManager 未初始化")

        if name == "task_list":
            if ctx and hasattr(ctx, "task_manager"):
                result = ctx.task_manager.render()
                return make_result(content=result)
            return make_result(ok=False, is_error=True, content="TaskManager 未初始化")

        if name == "task_add_dependency":
            if ctx and hasattr(ctx, "task_manager"):
                ctx.task_manager.add_dependency(args["task_id"], args["blocks_id"])
                return make_result(content=f"已添加依赖: #{args['task_id']} -> #{args['blocks_id']}")
            return make_result(ok=False, is_error=True, content="TaskManager 未初始化")

        if name == "task_complete":
            if ctx and hasattr(ctx, "task_manager"):
                ctx.task_manager.complete(args["task_id"])
                return make_result(content=f"已完成任务 #{args['task_id']}，自动解锁后续任务")
            return make_result(ok=False, is_error=True, content="TaskManager 未初始化")

        # s13: Background Tasks
        if name == "background_run":
            if ctx and hasattr(ctx, "background_manager"):
                task_id = ctx.background_manager.run(args["cmd"], cwd=cwd)
                return make_result(content=f"后台任务已启动: {task_id}")
            return make_result(ok=False, is_error=True, content="BackgroundManager 未初始化")

        if name == "background_check":
            if ctx and hasattr(ctx, "background_manager"):
                task = ctx.background_manager.check(args["task_id"])
                if task:
                    return make_result(content=str(task))
                return make_result(ok=False, is_error=True, content=f"后台任务不存在: {args['task_id']}")
            return make_result(ok=False, is_error=True, content="BackgroundManager 未初始化")

        # s04: Subagent
        if name == "task":
            from .subagent import run_subagent as _run_subagent
            prompt = args["prompt"]
            fork = args.get("fork", False)
            parent_msgs = ctx.messages if (fork and ctx) else None
            summary = _run_subagent(
                prompt, parent_messages=parent_msgs, run_tool_fn=run_tool
            )
            return make_result(content=summary)

        # s15: Teammate
        if name == "spawn_teammate":
            if ctx and hasattr(ctx, "teammate_manager"):
                result = ctx.teammate_manager.spawn(
                    name=args["name"], role=args["role"], prompt=args["prompt"],
                    run_tool_fn=run_tool,
                )
                return make_result(content=result)
            return make_result(ok=False, is_error=True, content="TeammateManager 未初始化")

        if name == "send_to_teammate":
            if ctx and hasattr(ctx, "teammate_manager"):
                ctx.teammate_manager.send(
                    "lead", args["name"], args["content"]
                )
                return make_result(content=f"已发给 {args['name']}: {args['content'][:50]}")
            return make_result(ok=False, is_error=True, content="TeammateManager 未初始化")

        if name == "list_teammates":
            if ctx and hasattr(ctx, "teammate_manager"):
                members = ctx.teammate_manager.list_members()
                return make_result(content=str(members))
            return make_result(ok=False, is_error=True, content="TeammateManager 未初始化")

        if name == "shutdown_teammate":
            if ctx and hasattr(ctx, "teammate_manager"):
                result = ctx.teammate_manager.shutdown(args["name"])
                return make_result(content=result)
            return make_result(ok=False, is_error=True, content="TeammateManager 未初始化")

        # s16: Protocol
        if name == "request_shutdown":
            if ctx and hasattr(ctx, "protocol_manager"):
                rid = ctx.protocol_manager.request_shutdown(args["name"])
                return make_result(content=f"关机请求已发送: {rid}")
            return make_result(ok=False, is_error=True, content="ProtocolManager 未初始化")

        if name == "respond_shutdown":
            if ctx and hasattr(ctx, "protocol_manager"):
                result = ctx.protocol_manager.handle_shutdown_response(
                    args["request_id"], args["approve"]
                )
                return make_result(content=result)
            return make_result(ok=False, is_error=True, content="ProtocolManager 未初始化")

        if name == "submit_plan":
            if ctx and hasattr(ctx, "protocol_manager"):
                rid = ctx.protocol_manager.submit_plan("lead", args["plan_text"])
                return make_result(content=f"计划已提交: {rid}")
            return make_result(ok=False, is_error=True, content="ProtocolManager 未初始化")

        if name == "review_plan":
            if ctx and hasattr(ctx, "protocol_manager"):
                result = ctx.protocol_manager.review_plan(
                    args["request_id"], args["approve"], args.get("feedback", "")
                )
                return make_result(content=result)
            return make_result(ok=False, is_error=True, content="ProtocolManager 未初始化")

        if name == "list_requests":
            if ctx and hasattr(ctx, "protocol_manager"):
                reqs = ctx.protocol_manager.list_requests(status=args.get("status"))
                return make_result(content=str(reqs))
            return make_result(ok=False, is_error=True, content="ProtocolManager 未初始化")

        # s17: Autonomous
        if name == "claim_task":
            if ctx and hasattr(ctx, "autonomous_manager"):
                result = ctx.autonomous_manager.claim_task(args["task_id"], "lead", source="manual")
                return make_result(content=result)
            return make_result(ok=False, is_error=True, content="AutonomousManager 未初始化")

        if name == "scan_claimable_tasks":
            if ctx and hasattr(ctx, "autonomous_manager"):
                tasks = ctx.autonomous_manager.scan_unclaimed_tasks(role=args.get("role"))
                return make_result(content=str(tasks))
            return make_result(ok=False, is_error=True, content="AutonomousManager 未初始化")

        if name == "read_claim_events":
            if ctx and hasattr(ctx, "autonomous_manager"):
                events = ctx.autonomous_manager.claim_log.read_all()
                return make_result(content=str(events))
            return make_result(ok=False, is_error=True, content="AutonomousManager 未初始化")

        # s05: Skills
        if name == "load_skill":
            if ctx and hasattr(ctx, "skill_registry"):
                text = ctx.skill_registry.load_full_text(args["name"])
                is_error = text.startswith("<error>")
                return make_result(content=text, is_error=is_error)
            return make_result(ok=False, is_error=True, content="SkillRegistry 未初始化")

        if name == "list_skills":
            if ctx and hasattr(ctx, "skill_registry"):
                manifests = ctx.skill_registry.list_manifests()
                lines = [f"- {m['name']}: {m['description']}" for m in manifests]
                return make_result(content="\n".join(lines) or "(无可用 skill)")
            return make_result(ok=False, is_error=True, content="SkillRegistry 未初始化")

        # s09: Memory
        if name == "save_memory":
            if ctx and hasattr(ctx, "memory_store"):
                try:
                    saved = ctx.memory_store.save(
                        name=args["name"],
                        description=args["description"],
                        mem_type=args["type"],
                        content=args["content"],
                    )
                    return make_result(
                        content=f"已保存 memory: {saved['name']} [{saved['type']}]\n"
                                f"路径: {saved['path']}"
                    )
                except ValueError as e:
                    return make_result(ok=False, is_error=True, content=str(e))
            return make_result(ok=False, is_error=True, content="MemoryStore 未初始化")

        if name == "get_memory":
            if ctx and hasattr(ctx, "memory_store"):
                mem = ctx.memory_store.get(args["name"])
                if not mem:
                    return make_result(ok=False, is_error=True,
                                       content=f"memory 不存在: {args['name']}")
                body = mem.get("body", "")
                return make_result(content=body)
            return make_result(ok=False, is_error=True, content="MemoryStore 未初始化")

        if name == "list_memories":
            if ctx and hasattr(ctx, "memory_store"):
                mems = ctx.memory_store.list_memories()
                if not mems:
                    return make_result(content="(无 memory)")
                lines = [f"- {m['name']} [{m.get('type', '?')}]: {m.get('description', '')}"
                         for m in mems]
                return make_result(content="\n".join(lines))
            return make_result(ok=False, is_error=True, content="MemoryStore 未初始化")

        if name == "delete_memory":
            if ctx and hasattr(ctx, "memory_store"):
                ok = ctx.memory_store.delete(args["name"])
                if ok:
                    return make_result(content=f"已删除 memory: {args['name']}")
                return make_result(ok=False, is_error=True,
                                   content=f"memory 不存在: {args['name']}")
            return make_result(ok=False, is_error=True, content="MemoryStore 未初始化")

        return make_result(ok=False, is_error=True, content=f"unknown tool: {name}")

    except Exception as e:
        return make_result(ok=False, is_error=True, content=f"ERROR: {e}")
