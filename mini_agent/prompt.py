"""
s10: System Prompt Construction (系统提示词构建)

核心: system prompt 不是一整块大字符串, 而是一条可维护的组装流水线。

设计要点:
  - 6 段组装 (按顺序):
      1. core        核心身份和行为说明
      2. tools       工具列表
      3. skills      skills 元信息
      4. memory      跨会话长期记忆
      5. claude_md   CLAUDE.md 指令链 (多级)
      6. dynamic     动态环境信息
  - DYNAMIC_BOUNDARY 标记: 上面更稳定, 下面更容易变
  - 边界 1: 稳定说明 vs 动态提醒
  - 边界 2: system prompt vs system reminder
  - 每段只负责一种来源, 便于测试/维护/缓存
"""
import os
from datetime import datetime
from pathlib import Path
from typing import Optional


DYNAMIC_BOUNDARY = "=== DYNAMIC_BOUNDARY ==="


# ---------------------------------------------------------------------------
# 段落常量
# ---------------------------------------------------------------------------

CORE_DEFAULT = "你是一个有用的助理。"


# ---------------------------------------------------------------------------
# SystemPromptBuilder
# ---------------------------------------------------------------------------

class SystemPromptBuilder:
    """系统提示词组装器.

    6 段按顺序拼接, 每段只负责一种来源.
    """

    def __init__(
        self,
        # 段 1: 核心
        core: str = CORE_DEFAULT,
        # 段 2: 工具
        tools: Optional[list[dict]] = None,
        # 段 3: skills (轻量元信息, 不含 body)
        skills: Optional[list[dict]] = None,
        # 段 4: memory
        memory_section: str = "",
        # 段 5: CLAUDE.md 指令链
        claude_md_chain: Optional[list[dict]] = None,
        # 段 6: dynamic
        cwd: str = "",
        model: str = "",
        date: str = "",
        mode: str = "default",
        extra_dynamic: str = "",
    ):
        self.core = core
        self.tools = tools or []
        self.skills = skills or []
        self.memory_section = memory_section
        self.claude_md_chain = claude_md_chain or []
        self.cwd = cwd
        self.model = model
        self.date = date
        self.mode = mode
        self.extra_dynamic = extra_dynamic

    # ---------- 6 段构建器 ----------

    def _build_core(self) -> str:
        if not self.core:
            return ""
        return f"# 核心身份与行为\n{self.core}"

    def _build_tools(self) -> str:
        if not self.tools:
            return ""
        lines = ["# 可用工具"]
        for t in self.tools:
            name = t.get("name", "?")
            desc = t.get("description", "").strip()
            lines.append(f"- **{name}**: {desc}")
        return "\n".join(lines)

    def _build_skills(self) -> str:
        if not self.skills:
            return ""
        lines = [
            "# 可用 Skills",
            "下列 skill 是按需加载的知识包, "
            "当任务匹配某个 skill 的描述时, 调用 load_skill(name=...) 加载完整正文.",
            "",
        ]
        for m in self.skills:
            name = m.get("name", "?")
            desc = m.get("description", "")
            lines.append(f"  - {name}: {desc}")
        return "\n".join(lines)

    def _build_memory(self) -> str:
        if not self.memory_section:
            return ""
        return f"# Long-term Memory\n{self.memory_section}"

    def _build_claude_md(self) -> str:
        if not self.claude_md_chain:
            return ""
        if not any(c.get("content", "").strip() for c in self.claude_md_chain):
            return ""

        lines = ["# CLAUDE.md 指令链", "以下是按层级叠加的规则, 越具体越优先.", ""]
        for entry in self.claude_md_chain:
            scope = entry.get("scope", "?")
            path = entry.get("path", "")
            content = entry.get("content", "").strip()
            if not content:
                continue
            lines.append(f"## {scope} ({path})")
            lines.append(content)
            lines.append("")
        return "\n".join(lines).rstrip()

    def _build_dynamic(self) -> str:
        """动态环境信息: date / cwd / model / mode / 临时提醒."""
        lines = [
            f"# 当前环境",
            f"- 日期: {self.date or 'unknown'}",
            f"- 工作目录: {self.cwd or 'unknown'}",
            f"- 模型: {self.model or 'unknown'}",
            f"- 权限模式: {self.mode}",
        ]
        if self.extra_dynamic.strip():
            lines.append("")
            lines.append(self.extra_dynamic.strip())
        return "\n".join(lines)

    # ---------- 拼接 ----------

    def build(self) -> str:
        """按顺序拼接 6 段, 用 DYNAMIC_BOUNDARY 分隔稳定/动态.

        前 5 段是稳定说明, 第 6 段是动态环境. 拼接后:
            [core + tools + skills + memory + claude_md]
            === DYNAMIC_BOUNDARY ===
            [dynamic]
        """
        stable_parts = [
            self._build_core(),
            self._build_tools(),
            self._build_skills(),
            self._build_memory(),
            self._build_claude_md(),
        ]
        stable = "\n\n".join(p for p in stable_parts if p.strip())

        dynamic = self._build_dynamic()

        if stable and dynamic:
            return f"{stable}\n\n{DYNAMIC_BOUNDARY}\n\n{dynamic}"
        return stable or dynamic

    # ---------- 调试 ----------

    def describe(self) -> str:
        """描述 6 段的非空情况, 方便调试."""
        return (
            f"core={bool(self.core.strip())}, "
            f"tools={len(self.tools)}, "
            f"skills={len(self.skills)}, "
            f"memory={bool(self.memory_section.strip())}, "
            f"claude_md={len(self.claude_md_chain)}, "
            f"dynamic=always"
        )


# ---------------------------------------------------------------------------
# CLAUDE.md 多级加载
# ---------------------------------------------------------------------------

def load_claude_md_chain(
    cwd: str,
    user_global: bool = True,
    extra_paths: Optional[list[str]] = None,
) -> list[dict]:
    """加载 CLAUDE.md 指令链 (教学版: 3 级).

    加载顺序 (从宽到窄):
      1. user global:    ~/.claude/CLAUDE.md
      2. project root:   <cwd>/CLAUDE.md
      3. subdir:         <cwd>/<extra_paths>/CLAUDE.md

    全部拼起来, 越具体越优先. 不覆盖, 不互相冲突.
    """
    chain = []

    if user_global:
        home = Path.home() / ".claude" / "CLAUDE.md"
        if home.exists():
            chain.append({
                "scope": "user_global",
                "path": str(home),
                "content": home.read_text(encoding="utf-8"),
            })

    if cwd:
        cwd_path = Path(cwd) / "CLAUDE.md"
        if cwd_path.exists():
            chain.append({
                "scope": "project_root",
                "path": str(cwd_path),
                "content": cwd_path.read_text(encoding="utf-8"),
            })

    if cwd and extra_paths:
        for sub in extra_paths:
            sub_path = Path(cwd) / sub / "CLAUDE.md"
            if sub_path.exists():
                chain.append({
                    "scope": f"subdir:{sub}",
                    "path": str(sub_path),
                    "content": sub_path.read_text(encoding="utf-8"),
                })

    return chain


# ---------------------------------------------------------------------------
# 便捷工厂
# ---------------------------------------------------------------------------

def build_prompt_from_agent(
    base_core: str,
    tools: list[dict],
    skill_registry=None,
    memory_section: str = "",
    cwd: str = "",
    model: str = "",
    mode: str = "default",
    extra_dynamic: str = "",
    claude_md_chain: Optional[list[dict]] = None,
) -> str:
    """从 agent 上下文一键构造 system prompt."""
    skills = skill_registry.list_manifests() if skill_registry else []
    builder = SystemPromptBuilder(
        core=base_core,
        tools=tools,
        skills=skills,
        memory_section=memory_section,
        claude_md_chain=claude_md_chain,
        cwd=cwd,
        model=model,
        date=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        mode=mode,
        extra_dynamic=extra_dynamic,
    )
    return builder.build()
