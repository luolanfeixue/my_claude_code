"""
MiniAgent 主循环 - 整合 //

变更点:
  - 使用 ToolUseContext 作为工具的共享环境 ()
  - 使用 TrackedTool 跟踪每个工具状态 ()
  - 使用 partition_tool_calls 分批，safe 工具并发执行 ()
  - 结果按原始顺序回写，不按完成顺序 ()
  - run_tool 返回 ToolResultEnvelope，提取 content 回传 API ()
"""
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from re import S

from anthropic import Anthropic
from dotenv import load_dotenv
from requests import session

from .budget import Budget
from .trace import Trace
from .compress import compress_if_long
from .approve import approve, PermissionSystem, READ_ONLY_TOOLS
from .context import ToolUseContext, TrackedTool
from .hook import HookRunner, EXIT_BLOCK, EXIT_INJECT, EXIT_CONTINUE
from .memory import MemoryStore, MEMORY_TOOLS
from .prompt import SystemPromptBuilder, load_claude_md_chain, DYNAMIC_BOUNDARY
from .pipeline import build_api_payload
from .recovery import (
    RecoveryState, choose_recovery, execute_recovery,
    CONTINUE_MESSAGE,
)
from .mcp import MCPManager, MCPClient, PluginLoader, route_tool, prefixed_name
from .tools import TOOLS, run_tool, partition_tool_calls, make_result
from .context_engine import ContextEngine
from .injection_guard import make_injection_guard, tag_message, source_of, message_text
from .todo import TodoManager
from .task import TaskManager
from .background import BackgroundManager
from .teammate import TeammateManager
from .protocol import ProtocolManager
from .autonomous import (
    AutonomousTeammate, ClaimEventLog, ClaimLock, is_claimable_task
)
from .skill import SkillRegistry

load_dotenv()

MODEL = "deepseek-v4-flash"


class MiniAgent:
    # 仓库根目录: 持久化文件 (.team/, .tasks/, .runtime-tasks/) 一律建在这里
    # 默认 = src/ 包的父目录 = mini_cluade_code/, 与 cwd 解耦
    DEFAULT_WORKSPACE = Path(__file__).resolve().parent.parent

    def __init__(self, system="", tools=None, budget=None,
                 trace=None, dangerous=None, max_steps=20,
                 workspace=None, cwd=None, skills_dir=None,
                 permission_mode="default", permissions_path=None,
                 injection_guard: bool = True):
        self.client = Anthropic(base_url="https://dashscope.aliyuncs.com/apps/anthropic")
        
        # workspace: 持久化文件根目录 (.team / .tasks / .runtime-tasks 一律在此)
        self.workspace = Path(workspace) if workspace else self.DEFAULT_WORKSPACE
        self.workspace.mkdir(parents=True, exist_ok=True)

        # skills_dir: 默认指向 workspace 下的 skills/
        if skills_dir is None:
            skills_dir = str(self.workspace / "skills")
        self.skills_dir = skills_dir

        self.dangerous = dangerous or set()

        # s05: Skill registry - 先于 system 构建, 让 system 自动注入目录
        # cwd 仍可用于工具沙箱路径, 但所有持久化文件走 workspace
        self.ctx = ToolUseContext(cwd=cwd or str(self.workspace), dangerous=self.dangerous)
        self.ctx.skill_registry = SkillRegistry(skills_dir=skills_dir)

        # s09: 记忆系统 - 先于 system 构建, 让 system 自动注入 memory section
        self.ctx.memory_store = MemoryStore(
            memory_dir=str(self.workspace / ".memory")
        )

        # 基础字段先初始化, 给 builder 引用
        base_tools = tools if tools is not None else TOOLS
        self.budget = budget or Budget(max_steps=max_steps)
        self.trace = trace or Trace()
        self.messages = []

        # s19: MCP 先建 manager + 加载 plugins (顺序敏感, 必须在合并 self.tools 之前)
        self.ctx.mcp_manager = MCPManager()
        self._load_plugins_to_mcp(workspace=str(self.workspace))

        # s19: 合并 self.tools (native + mcp), 让 system prompt 和 API payload 都能看到 mcp 工具
        mcp_tools = self.ctx.mcp_manager.get_all_tool_specs()
        self.tools = base_tools + mcp_tools

        # 11·05: 上下文工程引擎 (工具剪枝 / 相关性过滤 / lost-in-middle 重排 / 每成分预算)
        # 注意: self.tools 保持全量 (system prompt 与直接 build_api_payload 仍用全量);
        #       剪枝只发生在 live payload 准备 (_payload_tools), 不改动 self.tools。
        self.context_engine = ContextEngine()

        # s10: System Prompt - 用 6 段 builder 组装 (s05+s09+s19 都汇入这里)
        from datetime import datetime
        claude_md = load_claude_md_chain(cwd=str(self.workspace))
        builder = SystemPromptBuilder(
            core=system or "你是一个有用的助理。",
            tools=self.tools,
            skills=self.ctx.skill_registry.list_manifests(),
            memory_section=self.ctx.memory_store.render_section(),
            claude_md_chain=claude_md,
            cwd=str(self.workspace),
            model=MODEL,
            date=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            mode=permission_mode,
        )
        self.system = builder.build()

        # 所有持久化目录都基于 workspace, 与 cwd 解耦
        ws = str(self.workspace)

        # s03: TodoWrite - 挂载会话内计划管理器
        self.ctx.todo_manager = TodoManager()
        # s12: Task System - 挂载持久化任务管理器
        self.ctx.task_manager = TaskManager(tasks_dir=f"{ws}/.tasks")
        # s13: Background Tasks - 挂载后台任务管理器
        self.ctx.background_manager = BackgroundManager(runtime_dir=f"{ws}/.runtime-tasks")
        # s15: Teammate - 挂载持久队友管理器
        self.ctx.teammate_manager = TeammateManager(
            team_dir=f"{ws}/.team",
            client=self.client,
            max_idle_seconds=300,
        )
        # s16: Protocol - 挂载团队协议管理器
        self.ctx.protocol_manager = ProtocolManager(
            team_dir=f"{ws}/.team",
            teammate_manager=self.ctx.teammate_manager,
        )
        # s17: Autonomous - 创建认领锁和事件日志
        self._claim_lock = ClaimLock()
        self._claim_log = ClaimEventLog(log_path=f"{ws}/.tasks/claim_events.jsonl")
        # 暴露给 tools.py 使用的轻量管理器 (scan/claim 工具)
        self.ctx.autonomous_manager = _AutonomousHelper(
            task_manager=self.ctx.task_manager,
            claim_log=self._claim_log,
            claim_lock=self._claim_lock,
        )

        # s07: 权限系统 - 工具执行前必须过这条管道
        if permissions_path is None:
            permissions_path = str(self.workspace / ".permissions.json")
        self.ctx.permission_system = PermissionSystem(
            mode=permission_mode,
            rules_path=permissions_path,
        )

        # s08: Hook 系统 - 工具调用前后插入扩展行为
        self.ctx.hook_runner = HookRunner()

        # 14·27: PVE 注入护栏 — 每次工具调用前、动作真正执行前校验。
        # 参数里有注入 -> 拒绝; 上下文被投毒时调有后果的工具 -> 拒绝, 只读工具放行并记录。
        if injection_guard:
            self.ctx.hook_runner.register("PreToolUse", make_injection_guard(
                context_items=self._context_items,
                allowed_tools={t["name"] for t in self.tools},
                read_only_tools=READ_ONLY_TOOLS | {"get_memory", "list_memories"},
                trace=self.trace.log,
            ))

        # s11: 错误恢复状态
        self.recovery_state = RecoveryState()

    # ------------------------------------------------------------------
    # 工具执行核心 - 支持并发分批 ()
    # ------------------------------------------------------------------

    def _execute_single_tool(self, tracked: TrackedTool) -> dict:
        """执行单个工具，返回 tool_result dict。"""
        import time

        tracked.mark_executing()
        self.trace.log("tool_start", tracked.to_dict())

        # s08: PreToolUse hook - 工具执行前可被 hook 阻止或注入补充消息
        hr = getattr(self.ctx, "hook_runner", None)
        if hr is not None:
            pre = hr.run("PreToolUse", {
                "tool_name": tracked.name,
                "input": tracked.input or {},
            })
            if pre["exit_code"] == EXIT_BLOCK:
                msg = pre.get("message", "blocked by hook")
                tracked.mark_completed("blocked")
                self.trace.log("tool_end", {**tracked.to_dict(), "hook": pre})
                return {
                    "type": "tool_result",
                    "tool_use_id": tracked.id,
                    "content": f"HOOK_BLOCKED: {msg}",
                }
            elif pre["exit_code"] == EXIT_INJECT:
                # 注入的补充消息会作为额外 tool_result 提示模型
                # 这里直接返回消息, 让模型看到后再决定下一步
                tracked.mark_completed("injected")
                return {
                    "type": "tool_result",
                    "tool_use_id": tracked.id,
                    "content": pre.get("message", ""),
                }

        # s07: 权限检查 - 任何工具调用前必须过这条 4 步管道
        ps = getattr(self.ctx, "permission_system", None)
        if ps is not None:
            decision = ps.check_permission(tracked.name, tracked.input or {})
            if decision["behavior"] == "deny":
                reason = decision.get("reason", "denied")
                result = make_result(
                    ok=False, is_error=True,
                    content=f"PERMISSION_DENIED: {reason}",
                )
                tracked.mark_completed("denied")
                self.trace.log("tool_end", {**tracked.to_dict(), "decision": decision})
                return {
                    "type": "tool_result",
                    "tool_use_id": tracked.id,
                    "content": f"PERMISSION_DENIED: {reason}",
                }
            # allow / ask 都已通过 (ask 会调用 ask_fn 询问)
        else:
            # 旧接口: 保留 dangerous set 兼容
            if tracked.name in self.ctx.dangerous:
                if not approve(tracked.name, tracked.input):
                    result = make_result(ok=False, is_error=True, content="USER_REJECTED")
                    tracked.mark_completed("USER_REJECTED")
                    self.trace.log("tool_end", tracked.to_dict())
                return {
                    "type": "tool_result",
                    "tool_use_id": tracked.id,
                    "content": "USER_REJECTED",
                }

        # 对 unsafe 工具记录详细日志
        unsafe_tools = {"write_file", "run_shell"}
        start_time = None
        if tracked.name in unsafe_tools:
            start_time = time.time()
            print(f"  [串行] {tracked.name}({tracked.input}) 开始...")

        # 执行工具 (: 传入 ctx)
        envelope = run_tool(tracked.name, tracked.input, self.ctx)
        content = envelope["content"] if isinstance(envelope, dict) else str(envelope)

        if tracked.name in unsafe_tools and start_time is not None:
            elapsed = time.time() - start_time
            print(f"  [串行] {tracked.name}({tracked.input}) 完成，耗时 {elapsed:.3f}s")

        tracked.mark_completed(content)
        self.trace.log("tool_end", tracked.to_dict())

        return {
            "type": "tool_result",
            "tool_use_id": tracked.id,
            "content": content,
        }

    def _execute_batch_concurrent(self, tracked_list: list) -> list:
        """并发执行一批 safe 工具，结果按原始顺序返回 ()。"""
        results = [None] * len(tracked_list)

        if len(tracked_list) == 1:
            results[0] = self._execute_single_tool(tracked_list[0])
            return results

        with ThreadPoolExecutor(max_workers=len(tracked_list)) as executor:
            future_to_idx = {}
            for idx, tracked in enumerate(tracked_list):
                future = executor.submit(self._execute_single_tool, tracked)
                future_to_idx[future] = idx

            # : 按完成顺序收集，但写入原始位置
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                results[idx] = future.result()

        return results

    def _execute_tools(self, tool_blocks: list) -> list:
        """: 分批 -> 并发/串行 -> 按原始顺序合并结果。"""
        # 1. 创建 TrackedTool 跟踪每个工具
        tracked_list = [TrackedTool(b) for b in tool_blocks]

        # 2. 按并发安全性分批
        batches = partition_tool_calls(tool_blocks)

        # 3. 逐批执行，维护全局顺序
        # 用 block.id 建立映射，从 batches 找回 tracked
        id_to_tracked = {t.id: t for t in tracked_list}
        all_results = []

        for batch in batches:
            batch_tracked = [id_to_tracked[b.id] for b in batch["blocks"]]

            if batch["is_concurrency_safe"]:
                batch_results = self._execute_batch_concurrent(batch_tracked)
            else:
                # 串行执行
                batch_results = [self._execute_single_tool(t) for t in batch_tracked]

            all_results.extend(batch_results)

        return all_results

    # ------------------------------------------------------------------
    # 主循环
    # ------------------------------------------------------------------

    def _drain_notifications(self):
        """s13: 排空后台任务通知，注入到消息中。"""
        if not self.ctx.background_manager:
            return
        notifications = self.ctx.background_manager.drain_notifications()
        if notifications:
            text = "\n".join(
                f"[后台任务 {n['task_id']}] {n['status']} - {n['preview']}"
                for n in notifications
            )
            # 14·27: 后台任务的输出是工具产出的内容, 不是用户说的话
            self.messages.append(tag_message({"role": "user", "content": text}, "tool"))

    def _drain_lead_inbox(self):
        """s15: 排空主 agent (lead) 的邮箱，注入队友发来的消息。

        队友通过 send_to_teammate(name="lead", ...) 发来的消息，
        会写入 .team/inbox/lead.jsonl，主 agent 在每轮调模型前 poll 一次。
        """
        if not self.ctx.teammate_manager:
            return
        inbox_msgs = self.ctx.teammate_manager.read_inbox("lead")
        if not inbox_msgs:
            return
        for m in inbox_msgs:
            msg_type = m.get("type", "message")
            sender = m.get("from", "unknown")
            content = m.get("content", "")
            request_id = m.get("request_id", "")
            rid_hint = f" [request_id: {request_id}]" if request_id else ""
            # 14·27: 队友发来的消息属于检索到的外部内容, 标记来源以区别于用户
            self.messages.append(tag_message({
                "role": "user",
                "content": f"[队友消息 from={sender} type={msg_type}{rid_hint}] {content}",
            }, "teammate"))

    def _inject_todo_reminder(self):
        """s03: 如果连续几轮没更新计划，注入提醒。"""
        if not self.ctx.todo_manager:
            return
        self.ctx.todo_manager.tick()
        if self.ctx.todo_manager.should_remind():
            reminder = self.ctx.todo_manager.get_reminder()
            # 14·27: 这是运行时自己的提醒, 内容固定, 属于可信的系统消息
            self.messages.append(tag_message({"role": "user", "content": reminder}, "system"))

    def _load_plugins_to_mcp(self, workspace: str):
        """s19: 扫描 .claude-plugin/plugin.json, 注册到 MCPManager.

        教学版: 真实 MCP server 需要启子进程, 这里用 in-memory mock
        演示连接状态 + 工具合并.
        """
        loader = PluginLoader(workspace=workspace)
        for config in loader.to_server_configs(scope="project"):
            # 教学版: 用 mock handlers 替代真实进程
            mock_handlers = self._make_mock_handlers_for(config.name)
            client = MCPClient(config=config, mock_handlers=mock_handlers)
            self.ctx.mcp_manager.register_client(client)
            print(f"[MCP] Server '{config.name}' ({config.transport.value}) "
                  f"-> state={client.state.value}, "
                  f"tools={len(client.list_tools())}")

    def _make_mock_handlers_for(self, server_name: str) -> dict:
        """教学版 mock handlers: 简单返回 server 名称 + 参数."""
        return {
            "query": lambda args: f"[{server_name}/query] ok, args={args}",
            "list": lambda args: f"[{server_name}/list] items={args.get('limit', 10)}",
            "open": lambda args: f"[{server_name}/open] opened {args.get('target', '?')}",
        }

    def _call_model_with_recovery(self) -> object:
        """s11: 调 LLM, 出错或截断时按 choose_recovery 自动恢复.

        Returns: 正常的 response 对象
        Raises: 如果所有恢复路径都耗尽, 抛最后一次的原始异常
        """
        # s10a: 用 4 类输入管道组装最终 API payload
        payload = build_api_payload(
            system_prompt=self.system,
            raw_messages=self.messages,
            tools=self._payload_tools(),
            attachments=self._payload_attachments(),
            reminders=self._collect_reminders(),
            model=MODEL,
        )
        payload["thinking"] = {"type": "disabled"}

        # 内部包装: 调 LLM -> 分类 -> 恢复 -> 重试
        last_error = None
        while True:
            try:
                r = self.client.messages.create(**payload)
                # 成功: 重置 transport 计数, 检查 stop_reason
                self.recovery_state.reset_transport()
                decision = choose_recovery(r.stop_reason, None)
                if decision["kind"] == "continue":
                    new_messages, should_retry = execute_recovery(
                        decision, self.recovery_state, self.messages
                    )
                    if should_retry and new_messages is not None:
                        self.messages = new_messages
                        # 重新构造 payload (messages 变了)
                        payload = build_api_payload(
                            system_prompt=self.system,
                            raw_messages=self.messages,
                            tools=self._payload_tools(),
                            attachments=self._payload_attachments(),
                            reminders=self._collect_reminders(),
                            model=MODEL,
                        )
                        payload["thinking"] = {"type": "disabled"}
                        continue
                    # 预算耗尽
                    return r
                # 其他 stop_reason: 正常返回
                return r
            except Exception as e:
                last_error = e
                error_text = str(e)
                decision = choose_recovery(None, error_text)
                if decision["kind"] == "fail":
                    # 不可恢复, 抛出原异常
                    raise
                new_messages, should_retry = execute_recovery(
                    decision, self.recovery_state, self.messages
                )
                if not should_retry:
                    raise last_error
                if new_messages is not None:
                    self.messages = new_messages
                    # 重新构造 payload
                    payload = build_api_payload(
                        system_prompt=self.system,
                        raw_messages=self.messages,
                        tools=self._payload_tools(),
                        attachments=self._payload_attachments(),
                        reminders=self._collect_reminders(),
                        model=MODEL,
                    )
                    payload["thinking"] = {"type": "disabled"}

    def _collect_reminders(self) -> list[str]:
        """s10a: 收集本轮的临时 reminder, 交给 pipeline 统一追加到消息尾部.

        收集来源:
          - s13 后台任务完成通知 (drain 时直接 append 到 messages)
          - s03 失活提醒
          - 未来可扩展: hook 注入 / 工具错误提示
        """
        reminders = []
        # 注: s13 的 drain_notifications 在 _before_model_call 里已经直接
        # append 到 self.messages 了, 所以这里只收集后置的 reminder.
        # 后续可以扩展成把 reminder 列表单独维护, 走 pipeline.
        return reminders

    def _before_model_call(self):
        """主循环调用模型前的准备工作。"""
        # s13: 先排空后台任务通知
        self._drain_notifications()
        # s15: 排空主 agent 邮箱，接收队友消息
        self._drain_lead_inbox()
        # s03: 再检查是否需要 todo 提醒
        self._inject_todo_reminder()

    # ------------------------------------------------------------------
    # 11·05: 上下文工程 — live payload 准备 (剪枝 / 预算 / 过滤 / 重排)
    # ------------------------------------------------------------------

    def _latest_user_query(self) -> str:
        """取最近一条用户文本, 作为意图分类/相关性打分的 query。"""
        for m in reversed(self.messages):
            if m.get("role") != "user":
                continue
            c = m.get("content")
            if isinstance(c, str) and c.strip():
                return c
            if isinstance(c, list):
                txt = " ".join(b.get("text", "") for b in c
                               if isinstance(b, dict) and b.get("type") == "text")
                if txt.strip():
                    return txt
        return ""

    def _used_tool_names(self) -> set:
        """消息历史里已调用过的工具名 — 剪枝时强制保留, 保证 tool_use 历史合法。"""
        names = set()
        for m in self.messages:
            c = m.get("content")
            if isinstance(c, list):
                for b in c:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        names.add(b.get("name"))
        return names

    def _memory_attachments(self) -> list:
        """把长期记忆取成 {name, body} 附件, 供相关性过滤 + 重排。"""
        store = self.ctx.memory_store
        atts = []
        if store:
            for m in store.list_memories():
                full = store.get(m["name"])
                if full:
                    atts.append({"name": m["name"], "body": full.get("body", "")})
        return atts

    def _payload_tools(self) -> list:
        """按当前 query 剪枝工具 + 每成分预算报告 (记入 trace)。"""
        query = self._latest_user_query()
        result = self.context_engine.assemble(
            query, self.tools, system_prompt=self.system,
            history_text=json.dumps(self.messages, ensure_ascii=False),
            keep_names=self._used_tool_names(),
        )
        self.trace.log("context_budget", {
            "query": query[:80],
            "tools_before": result["tools_before"],
            "tools_after": result["tools_after"],
            "utilization": round(result["budget"].utilization(), 4),
            "waste": result["waste"],
        })
        return result["tools"]

    def _payload_attachments(self) -> list:
        """记忆附件按 query 做 相关性过滤 + lost-in-middle 重排。"""
        return self.context_engine.prepare_attachments(
            self._memory_attachments(), self._latest_user_query())

    def _context_items(self) -> list:
        """14·27: 当前上下文里的 (来源, 文本), 供注入校验器判断哪些内容不可信。"""
        items = [(source_of(m), message_text(m)) for m in self.messages]
        items += [("retrieved_memory", a.get("body", ""))
                  for a in self._payload_attachments()]
        return items

    def run(self, user_msg):
        self.messages.append({"role": "user", "content": user_msg})
        while True:
            self.messages = compress_if_long(self.client, MODEL, self.messages)
            self._before_model_call()
            # s11: 用 _call_model_with_recovery 自动处理 max_tokens / 超时 / 限流
            r = self._call_model_with_recovery()
            self.budget.add(r.usage)
            self.trace.log("llm", {"stop": r.stop_reason, "usage": r.usage.model_dump()})
            self.messages.append({"role": "assistant", "content": r.content})

            if r.stop_reason == "end_turn":
                return "".join(b.text for b in r.content if b.type == "text")

            # : 分批并发执行工具
            tool_blocks = [b for b in r.content if b.type == "tool_use"]
            tool_results = self._execute_tools(tool_blocks)
            self.messages.append(tag_message({"role": "user", "content": tool_results}, "tool"))

    def run_stream(self, user_msg):
        """流式版本"""
        self.messages.append({"role": "user", "content": user_msg})
        while True:
            self.messages = compress_if_long(self.client, MODEL, self.messages)
            # [DEBUG] 打印每次送入模型的 messages（压缩后的对话历史）
            # print(json.dumps(
            #     self.messages,
            #     default=lambda o: o.model_dump() if hasattr(o, "model_dump") else str(o),
            #     ensure_ascii=False, indent=2,
            # ), flush=True)
            
            self._before_model_call()
            # s10a: 用 4 类输入管道组装最终 API payload
            payload = build_api_payload(
                system_prompt=self.system,
                raw_messages=self.messages,
                tools=self._payload_tools(),
                attachments=self._payload_attachments(),
                reminders=self._collect_reminders(),
                model=MODEL,
            )
            payload["thinking"] = {"type": "disabled"}
            with self.client.messages.stream(**payload) as stream:
                for event in stream:
                    if event.type == "content_block_delta":
                        if event.delta.type == "text_delta":
                            print(event.delta.text, end="", flush=True)
                final = stream.get_final_message()

            self.budget.add(final.usage)
            self.trace.log("llm", {"stop": final.stop_reason, "usage": final.usage.model_dump()})
            self.messages.append({"role": "assistant", "content": final.content})
            print()

            if final.stop_reason == "end_turn":
                return

            tool_blocks = [b for b in final.content if b.type == "tool_use"]
            tool_results = self._execute_tools(tool_blocks)
            self.messages.append(tag_message({"role": "user", "content": tool_results}, "tool"))


# ---------------------------------------------------------------------------
# s17: 暴露给 tools.py 使用的轻量管理类
# ---------------------------------------------------------------------------

class _AutonomousHelper:
    """为 tools.py 中的 claim_task / scan_claimable_tasks / read_claim_events 工具服务。"""

    def __init__(self, task_manager, claim_log, claim_lock):
        self.task_manager = task_manager
        self.claim_log = claim_log
        self.claim_lock = claim_lock

    def scan_unclaimed_tasks(self, role=None):
        return [t for t in self.task_manager.list() if is_claimable_task(t, role=role)]

    def claim_task(self, task_id, owner, role=None, source="manual"):
        with self.claim_lock:
            task = self.task_manager.get(task_id)
            if task.get("owner"):
                return f"already claimed by {task['owner']}"
            import time as _time
            self.task_manager.update(
                task_id,
                owner=owner,
                status="in_progress",
                claimed_at=_time.time(),
                claim_source=source,
            )
            self.claim_log.log_claim(task_id, owner, role, source=source)
            return f"claim_task: {task_id} -> {owner}"
