"""
s07: Permission System (权限系统)

核心: 任何工具调用, 都不应该直接执行; 中间必须先过一条权限管道。

设计要点:
  - PermissionRule: {tool, behavior, path, content}
  - PermissionMode: default / plan / auto
  - 4 步管道 (按顺序检查):
      1. deny rules      命中 -> deny
      2. mode check      plan 模式拦所有写, auto 模式放所有读
      3. allow rules     命中 -> allow
      4. fallback        都没命中 -> ask
  - Bash 特殊处理: 模式匹配危险命令 (sudo, rm -rf, 命令替换, 重定向到关键路径)
  - 拒绝计数: 连续多次 deny 时给出 stuck 提示
  - 持久化: 规则可保存到 .permissions.json
"""
import fnmatch
import json
import re
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------------------------
# 常量: 工具分类
# ---------------------------------------------------------------------------

# 只读工具: read_file, calculator, list_skills, load_skill, list_teammates,
#            task_list, task_get, scan_claimable_tasks, read_claim_events,
#            list_requests, background_check 等
READ_ONLY_TOOLS = {
    "calculator", "read_file",
    "list_skills", "load_skill",
    "list_teammates", "list_teammates",
    "task_list", "task_get",
    "scan_claimable_tasks", "read_claim_events",
    "list_requests", "background_check",
}

# 写工具: 会修改系统状态
WRITE_TOOLS = {
    "write_file", "run_shell", "edit_file",
    "todo",
    "task_create", "task_update", "task_complete", "task_add_dependency",
    "spawn_teammate", "send_to_teammate", "shutdown_teammate",
    "claim_task",
    "request_shutdown", "respond_shutdown", "submit_plan", "review_plan",
    "background_run",
}

# 会派生子 agent / 修改协作流程的元工具
META_TOOLS = {"task"}


# ---------------------------------------------------------------------------
# Bash 安全模式: 危险命令正则
# ---------------------------------------------------------------------------

BASH_DENY_PATTERNS = [
    # 直接破坏性命令
    (r"\brm\s+(-[a-zA-Z]*f[a-zA-Z]*\s+)?-[a-zA-Z]*r[a-zA-Z]*\b", "rm -rf 类递归删除"),
    (r"\bsudo\b", "sudo 提权"),
    (r"\bchmod\s+777\b", "chmod 777"),
    (r"\bchown\s+-R\b", "chown -R"),
    (r"\bmkfs\b", "mkfs 格式化"),
    (r"\bdd\s+if=", "dd 块设备写入"),
    (r":\(\)\s*\{.*:\|:&.*\}\s*;\s*:", "fork bomb"),

    # shell 注入 / 替换
    (r"\$\([^)]+\)", "命令替换 $()"),
    (r"`[^`]+`", "命令替换 ``"),
    (r"\beval\b", "eval 执行"),
    (r"\bsource\b", "source 加载"),
    (r"\bexec\b", "exec 替换进程"),

    # 网络下载并执行
    (r"\bcurl\b.*\|\s*(sh|bash|zsh|python)", "curl 管道执行"),
    (r"\bwget\b.*\|\s*(sh|bash|zsh|python)", "wget 管道执行"),
]

# bash 关键路径写: 重定向到 /etc, /boot, /usr, /bin, /sbin
BASH_PROTECTED_PATHS = [
    "/etc", "/boot", "/usr", "/bin", "/sbin", "/lib", "/lib64",
    "/var/log", "/root/.ssh", "/var/lib",
]

BASH_WRITE_TO_PATH = re.compile(
    r"(>|>>|tee\s)\s*(['\"]?)(/[\w/.-]+)\2"
)


def bash_is_dangerous(cmd: str) -> Optional[str]:
    """检查 bash 命令是否命中危险模式。返回原因或 None。"""
    if not cmd:
        return None
    for pattern, reason in BASH_DENY_PATTERNS:
        if re.search(pattern, cmd):
            return f"bash 危险模式: {reason}"
    # 检查写保护路径
    for m in BASH_WRITE_TO_PATH.finditer(cmd):
        path = m.group(3)
        for protected in BASH_PROTECTED_PATHS:
            if path.startswith(protected):
                return f"bash 写入受保护路径: {path}"
    return None


# ---------------------------------------------------------------------------
# 规则匹配
# ---------------------------------------------------------------------------

def _rule_matches(rule: dict, tool_name: str, tool_input: dict) -> bool:
    """判断规则是否匹配。"""
    if rule.get("tool") != tool_name and rule.get("tool") != "*":
        return False

    path_pattern = rule.get("path")
    if path_pattern and tool_name in ("read_file", "write_file", "edit_file"):
        actual_path = tool_input.get("path", "")
        if not fnmatch.fnmatch(actual_path, path_pattern):
            return False

    content_pattern = rule.get("content")
    if content_pattern and tool_name == "run_shell":
        cmd = tool_input.get("cmd", "")
        if not fnmatch.fnmatch(cmd, content_pattern):
            return False

    return True


# ---------------------------------------------------------------------------
# PermissionSystem
# ---------------------------------------------------------------------------

class PermissionSystem:
    """权限系统: 任何工具调用前先过这条管道。"""

    def __init__(self, mode: str = "default",
                 rules_path: Optional[str] = None,
                 ask_fn=None):
        """
        mode: "default" | "plan" | "auto"
        rules_path: 持久化路径 (.permissions.json)
        ask_fn: 用户确认函数, 签名为 fn(tool_name, tool_input) -> bool
        """
        assert mode in ("default", "plan", "auto"), f"invalid mode: {mode}"
        self.mode = mode
        self.rules_path = Path(rules_path) if rules_path else None
        self.ask_fn = ask_fn or self._default_ask

        # 规则表
        self.deny_rules: list[dict] = []
        self.allow_rules: list[dict] = []

        # 内置默认规则 (始终生效)
        self._builtin_deny()

        # 加载持久化规则
        if self.rules_path and self.rules_path.exists():
            self._load()

        # 统计: 用于 stuck 检测
        self.recent_decisions = []  # [(tool, behavior), ...]

    # ---------- 模式切换 ----------

    def set_mode(self, mode: str):
        assert mode in ("default", "plan", "auto")
        self.mode = mode

    # ---------- 内置规则 ----------

    def _builtin_deny(self):
        """始终生效的硬性 deny 规则。"""
        # bash 危险模式: 由 check_permission 中专门处理
        # 路径逃逸: 防止 write_file 写到 cwd 外
        self.deny_rules.append({
            "tool": "write_file",
            "behavior": "deny",
            "path": "../*",  # 简单启发式
            "reason": "路径逃逸 (../)",
        })
        self.deny_rules.append({
            "tool": "write_file",
            "behavior": "deny",
            "path": "/etc/*",
            "reason": "禁止写入 /etc",
        })
        self.deny_rules.append({
            "tool": "write_file",
            "behavior": "deny",
            "path": "/usr/*",
            "reason": "禁止写入 /usr",
        })

    # ---------- 4 步管道 ----------

    def check_permission(self, tool_name: str, tool_input: dict) -> dict:
        """4 步权限检查, 返回 {behavior, reason}."""
        decision = None

        # Step 1: deny rules
        for rule in self.deny_rules:
            if _rule_matches(rule, tool_name, tool_input):
                decision = {"behavior": "deny", "reason": rule.get("reason", f"deny rule: {rule}")}
                break

        # Step 2: mode check
        if decision is None:
            if self.mode == "plan" and tool_name in WRITE_TOOLS:
                decision = {"behavior": "deny", "reason": f"plan 模式禁止写操作: {tool_name}"}
            elif self.mode == "auto" and tool_name in READ_ONLY_TOOLS:
                decision = {"behavior": "allow", "reason": f"auto 模式放行读操作: {tool_name}"}

        # Step 2.5: bash 特别检查
        if decision is None and tool_name == "run_shell":
            danger = bash_is_dangerous(tool_input.get("cmd", ""))
            if danger:
                decision = {"behavior": "deny", "reason": danger}

        # Step 3: allow rules
        if decision is None:
            for rule in self.allow_rules:
                if _rule_matches(rule, tool_name, tool_input):
                    decision = {"behavior": "allow", "reason": f"allow rule: {rule.get('tool')}"}
                    break

        # Step 4: fallback -> ask
        if decision is None:
            if tool_name in READ_ONLY_TOOLS or tool_name in META_TOOLS:
                # 读 / 元操作直接放行, 减少噪音
                decision = {"behavior": "allow",
                            "reason": f"读/元操作默认放行: {tool_name}"}
            else:
                ok = self.ask_fn(tool_name, tool_input)
                if ok:
                    decision = {"behavior": "allow", "reason": "用户批准"}
                else:
                    decision = {"behavior": "deny", "reason": "用户拒绝"}

        # 记录 + stuck 检测
        self.recent_decisions.append((tool_name, decision["behavior"]))
        if len(self.recent_decisions) > 10:
            self.recent_decisions = self.recent_decisions[-10:]

        return decision

    def is_stuck(self, threshold: int = 3) -> bool:
        """连续多次 deny 时返回 True, 提示 agent 卡住了。"""
        if len(self.recent_decisions) < threshold:
            return False
        recent = self.recent_decisions[-threshold:]
        return all(b == "deny" for _, b in recent)

    # ---------- 规则增删 ----------

    def add_rule(self, rule: dict):
        """添加规则, behavior: allow / deny."""
        rule.setdefault("reason", "用户自定义")
        if rule.get("behavior") == "allow":
            self.allow_rules.append(rule)
        else:
            self.deny_rules.append(rule)

    # ---------- 持久化 ----------

    def _load(self):
        if not self.rules_path.exists():
            return
        with open(self.rules_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.mode = data.get("mode", self.mode)
        self.allow_rules.extend(data.get("allow_rules", []))
        self.deny_rules.extend(data.get("deny_rules", []))

    def save(self):
        if not self.rules_path:
            return
        data = {
            "mode": self.mode,
            "allow_rules": self.allow_rules,
            "deny_rules": self.deny_rules,
        }
        self.rules_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.rules_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    # ---------- 默认 ask ----------

    @staticmethod
    def _default_ask(tool_name: str, tool_input: dict) -> bool:
        print(f"\n[审批] Agent 要执行: {tool_name}({tool_input})")
        ans = input("批准吗 (y/N): ").strip().lower()
        return ans == "y"


# ---------------------------------------------------------------------------
# 兼容旧接口: DANGEROUS / approve()
# ---------------------------------------------------------------------------

DANGEROUS = set(WRITE_TOOLS)


def approve(name, args) -> bool:
    """兼容旧接口: 对危险工具用 stdin 询问。"""
    if name not in DANGEROUS:
        return True
    print(f"\n[审批] Agent 要执行: {name}({args})")
    ans = input("批准吗 (y/N): ").strip().lower()
    return ans == "y"
