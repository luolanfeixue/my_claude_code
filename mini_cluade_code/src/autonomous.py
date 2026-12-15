"""
s17: Autonomous Agents - 自治智能体

核心: 空闲时，按规则检查两类新输入: 邮箱和任务板。

设计要点:
  - WORK <-> IDLE 状态机
  - Claimable Predicate: 4 个条件 (status=pending, no owner, no blockedBy, role match)
  - 原子认领: with claim_lock 防止重复认领
  - Claim Event Log: 写入 .tasks/claim_events.jsonl
  - 身份重注入: idle 恢复或压缩后，强制补 <identity> 块
  - 长时间无事 shutdown
"""
import json
import time
from pathlib import Path


# ---------- Claimable Predicate ----------

def is_claimable_task(task, role=None):
    """判断任务是否可以安全认领。

    4 个条件缺一不可:
      - status == "pending"
      - 没有 owner
      - 没有前置阻塞
      - 角色匹配 (claim_role / required_role)
    """
    if task.get("status") != "pending":
        return False
    if task.get("owner"):
        return False
    if task.get("blockedBy"):
        return False
    if not _task_allows_role(task, role):
        return False
    return True


def _task_allows_role(task, role):
    """角色条件判定。"""
    if role is None:
        return True  # 不限制角色
    claim_role = task.get("claim_role")
    required_role = task.get("required_role")
    if claim_role and claim_role != role:
        return False
    if required_role and required_role != role:
        return False
    return True


# ---------- Claim Event Log ----------

class ClaimEventLog:
    """认领事件日志，写入 .tasks/claim_events.jsonl。"""

    def __init__(self, log_path=".tasks/claim_events.jsonl"):
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def log_claim(self, task_id, owner, role, source="manual"):
        event = {
            "event": "task.claimed",
            "task_id": task_id,
            "owner": owner,
            "role": role or "",
            "source": source,
            "ts": time.time(),
        }
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def read_all(self):
        if not self.log_path.exists():
            return []
        events = []
        with open(self.log_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    events.append(json.loads(line))
        return events


# ---------- Atomic Claim ----------

class ClaimLock:
    """认领原子锁。"""
    def __init__(self):
        import threading
        self._lock = threading.Lock()

    def __enter__(self):
        self._lock.acquire()
        return self

    def __exit__(self, *args):
        self._lock.release()


# ---------- Identity Context ----------

def ensure_identity_context(messages, name, role, team_name):
    """确保 messages 开头有身份块。"""
    if not messages:
        return messages

    # 检查首条消息是否含 <identity>
    first_content = messages[0].get("content", "")
    if isinstance(first_content, str) and "<identity>" in first_content:
        return messages

    identity_msg = {
        "role": "user",
        "content": f"<identity>You are '{name}', role: {role}, team: {team_name}. Continue your work.</identity>"
    }
    ack_msg = {
        "role": "assistant",
        "content": f"I am {name}. Continuing."
    }
    return [identity_msg, ack_msg] + list(messages)


# ---------- Autonomous Teammate ----------

class AutonomousTeammate:
    """带自治认领能力的队友。

    在 WORK 阶段跑 agent loop
    在 IDLE 阶段检查邮箱和任务板
    """

    def __init__(self, name, role, team_name, teammate_manager,
                 task_manager, claim_log, claim_lock,
                 client, model, system=None, tools=None,
                 run_tool_fn=None, max_idle_seconds=60, poll_interval=3):
        self.name = name
        self.role = role
        self.team_name = team_name
        self.teammate_manager = teammate_manager
        self.task_manager = task_manager
        self.claim_log = claim_log
        self.claim_lock = claim_lock
        self.client = client
        self.model = model
        self.system = system or f"你是 {name}，角色: {role}。"
        self.tools = tools or []
        self.run_tool_fn = run_tool_fn
        self.max_idle_seconds = max_idle_seconds
        self.poll_interval = poll_interval

        self.messages = []
        self.idle_since = None

    def loop(self):
        """WORK <-> IDLE 主循环。"""
        while True:
            # 检查 shutdown 信号
            member = self.teammate_manager.get_member(self.name)
            if member and member.get("status") == "shutdown":
                break

            # WORK 阶段
            worked = self.work_phase()
            if worked:
                self.idle_since = None
                continue

            # IDLE 阶段: 先看邮箱，再看任务板
            should_resume = self.idle_phase()
            if not should_resume:
                # 长时间无事，shutdown
                self.teammate_manager._update_member(self.name, status="shutdown")
                break

            time.sleep(self.poll_interval)

    def work_phase(self):
        """执行一轮工作，返回 True 表示做了事。"""
        if not self.messages:
            return False

        try:
            r = self.client.messages.create(
                model=self.model,
                max_tokens=2048,
                system=self.system,
                tools=self.tools,
                messages=self.messages,
                thinking={"type": "disabled"}
            )
            self.messages.append({"role": "assistant", "content": r.content})

            if r.stop_reason == "end_turn":
                return True  # 至少跑了模型调用

            # 处理工具
            tool_results = []
            for b in r.content:
                if b.type == "tool_use":
                    if self.run_tool_fn:
                        env = self.run_tool_fn(b.name, b.input)
                        content = env["content"] if isinstance(env, dict) else str(env)
                    else:
                        content = f"(no tool runner)"
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": b.id,
                        "content": content,
                    })
            if tool_results:
                self.messages.append({"role": "user", "content": tool_results})
                return True
        except Exception as e:
            self.messages.append({"role": "user", "content": f"ERROR: {e}"})
            return True

        return False

    def idle_phase(self):
        """IDLE 阶段: 先看邮箱，再按角色扫描任务板。返回 True 表示有活干。"""
        # 1. 看邮箱
        inbox_msgs = self.teammate_manager.read_inbox(self.name)
        if inbox_msgs:
            for m in inbox_msgs:
                self.messages.append({
                    "role": "user",
                    "content": json.dumps(m, ensure_ascii=False)
                })
            return True

        # 2. 扫描可认领任务
        unclaimed = self.scan_unclaimed_tasks(self.role)
        if unclaimed:
            task = unclaimed[0]
            claim_result = self.claim_task(task["id"], source="auto")
            if "already claimed" not in claim_result and "claim" in claim_result.lower():
                # 认领成功: 补身份 + 塞任务提示
                self.messages = ensure_identity_context(
                    self.messages, self.name, self.role, self.team_name
                )
                self.messages.append({
                    "role": "user",
                    "content": f"<auto-claimed>Task #{task['id']}: {task['subject']}</auto-claimed>"
                })
                self.messages.append({
                    "role": "assistant",
                    "content": f"{claim_result}. Working on it."
                })
                return True

        # 3. 长时间无事
        if self.idle_since is None:
            self.idle_since = time.time()
        if time.time() - self.idle_since > self.max_idle_seconds:
            return False

        return True  # 继续轮询

    def scan_unclaimed_tasks(self, role=None):
        """扫描可认领任务。"""
        all_tasks = self.task_manager.list()
        return [t for t in all_tasks if is_claimable_task(t, role=role)]

    def claim_task(self, task_id, source="manual"):
        """原子认领任务。"""
        with self.claim_lock:
            task = self.task_manager.get(task_id)
            if task.get("owner"):
                return f"already claimed by {task['owner']}"

            self.task_manager.update(
                task_id,
                owner=self.name,
                status="in_progress",
                claimed_at=time.time(),
                claim_source=source,
            )
            self.claim_log.log_claim(task_id, self.name, self.role, source=source)
            return f"claim_task: {task_id} -> {self.name}"


# 父智能体可用的工具 schemas
AUTONOMOUS_TOOLS = [
    {
        "name": "spawn_autonomous_teammate",
        "description": "创建一个能自治认领任务的持久队友（空闲时自动扫描任务板，认领符合角色的无主任务并执行）。用于希望队友自己找活干、不需要逐个派活时。不要用于只需被动接消息的队友（用 spawn_teammate），也不要用于一次性子任务（用 task）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "队友名字，团队内唯一"},
                "role": {"type": "string", "description": "队友角色，如 coder/tester"},
                "prompt": {"type": "string", "description": "初始任务"},
                "claim_role": {
                    "type": "string",
                    "description": "该队友只认领带此 claim_role 的任务 (可选)"
                }
            },
            "required": ["name", "role", "prompt"]
        }
    },
    {
        "name": "claim_task",
        "description": "以 lead 身份手动认领一个无主任务（原子操作：已有 owner 会返回 already claimed；成功后任务变为 in_progress 并记录认领事件）。用于 lead 要亲自做某个任务、防止队友抢走时。不要用于给队友派活（用 task_update 改 owner 或 send_to_teammate），也不要用于查看可认领列表（用 scan_claimable_tasks）。",
        "input_schema": {
            "type": "object",
            "properties": {"task_id": {"type": "integer", "description": "要认领的任务 ID（整数，须无 owner，见 scan_claimable_tasks）"}},
            "required": ["task_id"]
        }
    },
    {
        "name": "scan_claimable_tasks",
        "description": "扫描任务板，列出当前可认领的任务（无 owner、未被阻塞、状态 pending；可按角色过滤）。用于认领前先看有哪些活可干时。不要用于实际认领（用 claim_task），也不要用于查看全部任务含已认领的（用 task_list）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "role": {"type": "string", "description": "按角色过滤（可选），只列出该角色可认领的任务；不填列出全部可认领任务"}
            },
            "required": []
        }
    },
    {
        "name": "read_claim_events",
        "description": "读取认领事件日志（.tasks/claim_events.jsonl 的全部记录：谁在何时以何种方式认领了哪个任务）。用于排查任务归属、确认认领历史时。不要用于查看任务当前状态（用 task_get），也不要用于认领任务（用 claim_task）。",
        "input_schema": {"type": "object", "properties": {}, "required": []}
    },
]
