"""
s15: Agent Teams - 持久队友系统

核心: teammate 不是"多一个模型调用"，而是"多一个长期存在的执行者"。

设计要点:
  - 名册: .team/config.json 持久化所有队友
  - 邮箱: .team/inbox/<name>.jsonl 一队友一文件
  - 独立循环: 每个队友有自己的 messages + 自己的 inbox
  - 状态: working / idle / shutdown
  - 后台线程跑, 长时间空闲可退出
"""
import json
import threading
import time
from pathlib import Path

from anthropic import Anthropic


class TeammateManager:
    """持久队友管理器。

    负责:
      - 维护 .team/config.json 名册
      - 管理 .team/inbox/<name>.jsonl 邮箱
      - 启动/关闭队友的独立循环
    """

    def __init__(self, team_dir=".team", client=None,
                 model="deepseek-v4-flash", max_idle_seconds=60):
        self.team_dir = Path(team_dir)
        self.team_dir.mkdir(parents=True, exist_ok=True)
        self.inbox_dir = self.team_dir / "inbox"
        self.inbox_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.team_dir / "config.json"

        self.client = client or Anthropic(base_url="https://dashscope.aliyuncs.com/apps/anthropic")
        self.model = model
        self.max_idle_seconds = max_idle_seconds

        self.config = self._load_config()
        self.threads = {}  # name -> Thread
        self.agents = {}   # name -> Teammate (in-memory)

    # ---------- 名册管理 ----------

    def _load_config(self):
        if self.config_path.exists():
            with open(self.config_path, "r", encoding="utf-8") as f:
                return json.load(f)
        return {"team_name": "default", "members": []}

    def _save_config(self):
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(self.config, f, indent=2, ensure_ascii=False)

    def _inbox_path(self, name):
        return self.inbox_dir / f"{name}.jsonl"

    def list_members(self):
        return list(self.config["members"])

    def get_member(self, name):
        for m in self.config["members"]:
            if m["name"] == name:
                return m
        return None

    def _update_member(self, name, **fields):
        for m in self.config["members"]:
            if m["name"] == name:
                m.update(fields)
                self._save_config()
                return m
        return None

    # ---------- 邮箱 ----------

    def send(self, sender, to, content, msg_type="message", extra=None):
        """发消息给某个队友。"""
        msg = {
            "type": msg_type,
            "from": sender,
            "to": to,
            "content": content,
            "timestamp": time.time(),
        }
        if extra:
            msg.update(extra)

        inbox = self._inbox_path(to)
        with open(inbox, "a", encoding="utf-8") as f:
            f.write(json.dumps(msg, ensure_ascii=False) + "\n")

    def read_inbox(self, name):
        """读出该队友邮箱中所有消息并清空。"""
        inbox = self._inbox_path(name)
        if not inbox.exists():
            return []

        messages = []
        with open(inbox, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    messages.append(json.loads(line))

        # 清空邮箱
        inbox.write_text("")

        return messages

    # ---------- 队友生命周期 ----------

    def spawn(self, name, role, prompt, system=None, tools=None, run_tool_fn=None):
        """spawn 一个持久队友，启动独立循环线程。"""
        # 写入名册
        if self.get_member(name):
            return f"队友已存在: {name}"

        member = {"name": name, "role": role, "status": "working"}
        self.config["members"].append(member)
        self._save_config()

        # 启动线程
        agent = Teammate(
            name=name, role=role, prompt=prompt,
            system=system, tools=tools,
            client=self.client, model=self.model,
            manager=self, run_tool_fn=run_tool_fn,
            max_idle_seconds=self.max_idle_seconds,
        )
        self.agents[name] = agent
        self.threads[name] = threading.Thread(
            target=agent.loop, daemon=True
        )
        self.threads[name].start()

        return f"已 spawn 队友: {name} ({role})"

    def shutdown(self, name):
        """请求关闭某个队友 (异步，队友需先处理积压消息)。"""
        self._update_member(name, status="shutdown")
        return f"已请求关闭 {name}"


class Teammate:
    """单个持久队友。

    每个队友有:
      - 自己的 messages
      - 自己的 inbox
      - 自己的 agent loop
      - 状态机: working -> idle -> shutdown
    """

    def __init__(self, name, role, prompt, system, tools, client, model,
                 manager, run_tool_fn, max_idle_seconds):
        self.name = name
        self.role = role
        self.manager = manager
        self.run_tool_fn = run_tool_fn
        self.system = system or f"你是 {name}，角色: {role}。"
        self.tools = tools or []
        self.client = client
        self.model = model
        self.max_idle_seconds = max_idle_seconds

        self.messages = [{"role": "user", "content": prompt}]
        self.idle_since = None

    def loop(self):
        """队友的主循环。"""
        while True:
            member = self.manager.get_member(self.name)
            if member and member.get("status") == "shutdown":
                break

            # 先看邮箱
            inbox_msgs = self.manager.read_inbox(self.name)
            for m in inbox_msgs:
                self.messages.append({
                    "role": "user",
                    "content": json.dumps(m, ensure_ascii=False)
                })

            if inbox_msgs:
                # 有新消息，继续工作
                self._work_phase()
                self.idle_since = None
                continue

            # 没有消息，进入 idle
            if self.idle_since is None:
                self.idle_since = time.time()

            if time.time() - self.idle_since > self.max_idle_seconds:
                # 长时间无事，关闭
                self.manager._update_member(self.name, status="shutdown")
                break

            time.sleep(2)

    def _work_phase(self):
        """执行一轮工作。"""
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
                return

            # 处理工具
            tool_results = []
            for b in r.content:
                if b.type == "tool_use":
                    if self.run_tool_fn:
                        env = self.run_tool_fn(b.name, b.input)
                        content = env["content"] if isinstance(env, dict) else str(env)
                    else:
                        content = f"(no tool runner: {b.name})"
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": b.id,
                        "content": content,
                    })
            if tool_results:
                self.messages.append({"role": "user", "content": tool_results})
        except Exception as e:
            self.messages.append({"role": "user", "content": f"ERROR: {e}"})


# 父智能体可用的工具 schemas
TEAMMATE_TOOLS = [
    {
        "name": "spawn_teammate",
        "description": "创建一个持久队友并启动它的独立后台循环（队友有自己的上下文和邮箱，能反复接活，直到被关闭）。用于需要长期分工协作的角色，如专职 coder/tester。不要用于一次性的子任务（用 task），也不要用于需要自动认领任务的队友（用 spawn_autonomous_teammate）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "队友名字，团队内唯一；后续发消息、关闭都用它"},
                "role": {"type": "string", "description": "队友角色，如 coder/tester，决定它的分工"},
                "prompt": {"type": "string", "description": "给队友的初始任务描述"}
            },
            "required": ["name", "role", "prompt"]
        }
    },
    {
        "name": "send_to_teammate",
        "description": "向一个队友发消息（消息进入对方邮箱，对方下一轮工作前读出；发送后立即返回，不等回复）。用于给队友派新活、同步信息或回应它的请求时。不要用于期待立即拿到执行结果（用 task），也不要用于关闭队友（用 shutdown_teammate 或 request_shutdown）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "目标队友名字（须已存在，见 list_teammates）"},
                "content": {"type": "string", "description": "消息正文"}
            },
            "required": ["name", "content"]
        }
    },
    {
        "name": "list_teammates",
        "description": "列出团队名册：所有队友的名字、角色和状态（working/idle/shutdown）。用于确认队友是否存在、是否还在运行时。不要用于查看任务板（用 task_list），也不要用于查看协议请求（用 list_requests）。",
        "input_schema": {"type": "object", "properties": {}, "required": []}
    },
    {
        "name": "shutdown_teammate",
        "description": "直接把一个队友标记为 shutdown（异步生效：队友处理完积压消息后退出；不经过对方同意）。用于 lead 决定立即停用某个队友时。不要用于需要对方确认的优雅关机流程（用 request_shutdown，由对方 respond_shutdown 回应）。",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "要关闭的队友名字（须已存在，见 list_teammates）"}},
            "required": ["name"]
        }
    },
]
