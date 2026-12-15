"""
s05: Skills - 按需知识加载

核心: 不是把所有知识永远塞进 prompt，而是在需要的时候再加载正确那一份。

设计要点:
  - SkillManifest: 轻量元信息 (name + description)
  - SkillDocument: manifest + body (完整正文)
  - SkillRegistry: 统一注册表，回答"有哪些" + "某个的完整内容"
  - 两层加载:
      第 1 层: system prompt 里只放目录 (轻量发现)
      第 2 层: 模型调用 load_skill 才把完整正文注入上下文
  - 文件结构: skills/<name>/SKILL.md, frontmatter 写元信息
"""
import re
from pathlib import Path


# ---------------------------------------------------------------------------
# Frontmatter 解析
# ---------------------------------------------------------------------------

FRONTMATTER_RE = re.compile(
    r'^---\s*\n(.*?)\n---\s*\n(.*)$',
    re.DOTALL
)


def parse_frontmatter(text: str):
    """解析 SKILL.md 的 frontmatter，返回 (meta_dict, body_text)。

    格式:
        ---
        name: code-review
        description: Checklist for reviewing code changes
        ---

        正文...
    """
    m = FRONTMATTER_RE.match(text)
    if not m:
        # 没有 frontmatter, 整个文件作为 body
        return {}, text

    meta_text, body = m.group(1), m.group(2)
    meta = {}
    for line in meta_text.splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()

    return meta, body


# ---------------------------------------------------------------------------
# SkillRegistry
# ---------------------------------------------------------------------------

class SkillRegistry:
    """Skill 注册表: 把 skills/ 目录下的所有 SKILL.md 加载为可用知识包。"""

    def __init__(self, skills_dir="skills"):
        self.skills_dir = Path(skills_dir)
        self.skills = {}  # name -> {manifest, body}
        self._load_all()

    def _load_all(self):
        """扫描 skills_dir 加载所有 SKILL.md。"""
        if not self.skills_dir.exists():
            return

        for path in sorted(self.skills_dir.rglob("SKILL.md")):
            text = path.read_text(encoding="utf-8")
            meta, body = parse_frontmatter(text)
            # 名字: meta.name 优先, 否则用目录名
            name = meta.get("name") or path.parent.name
            description = meta.get("description", "")

            self.skills[name] = {
                "manifest": {
                    "name": name,
                    "description": description,
                    "path": str(path),
                },
                "body": body.strip(),
            }

    # ---------- 轻量发现 ----------

    def list_manifests(self):
        """返回所有 skill 的轻量目录 (用于 system prompt)。"""
        return [s["manifest"] for s in self.skills.values()]

    def describe_available(self) -> str:
        """渲染成 system prompt 友好的目录文本。"""
        if not self.list_manifests():
            return "  (无可用 skill)"

        lines = []
        for m in self.list_manifests():
            lines.append(f"  - {m['name']}: {m['description']}")
        return "\n".join(lines)

    # ---------- 按需深加载 ----------

    def load_full_text(self, name: str) -> str:
        """加载某个 skill 的完整正文。模型通过工具调用触发。"""
        if name not in self.skills:
            available = ", ".join(self.skills.keys()) or "(无)"
            return f"<error>skill 不存在: {name}。可用: {available}</error>"

        skill = self.skills[name]
        return (
            f'<skill name="{skill["manifest"]["name"]}">\n'
            f'{skill["body"]}\n'
            f'</skill>'
        )

    def has(self, name: str) -> bool:
        return name in self.skills

    def __len__(self):
        return len(self.skills)

    def __contains__(self, name):
        return name in self.skills


# ---------------------------------------------------------------------------
# System prompt 注入
# ---------------------------------------------------------------------------

def build_system_with_skills(base_system: str, registry: SkillRegistry) -> str:
    """在 system prompt 末尾追加 skill 目录 (轻量发现层)."""
    if not registry:
        return base_system

    skill_section = (
        "\n\n# 可用 Skills\n"
        "下列 skill 是按需加载的知识包，"
        "当任务匹配某个 skill 的描述时，调用 load_skill(name=...) 加载完整正文。\n\n"
        f"{registry.describe_available()}\n"
    )
    return base_system + skill_section


# ---------------------------------------------------------------------------
# 工具 schema (供 agent 暴露给模型)
# ---------------------------------------------------------------------------

SKILL_TOOLS = [
    {
        "name": "load_skill",
        "description": "加载一个 skill 的完整正文并注入当前上下文（skill 是可复用的领域知识包；正文作为工具结果返回，名字不存在时返回 <error> 开头的报错）。用于当前任务需要某个领域的详细操作指南、且目录里有对应 skill 时。不要用于浏览有哪些 skill（用 list_skills），也不要用于保存跨会话记忆（用 save_memory）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "skill 名字 (见 system prompt 中的可用列表)",
                }
            },
            "required": ["name"]
        }
    },
    {
        "name": "list_skills",
        "description": "列出所有可用 skill 的轻量目录（只有 name + description，不含正文）。用于先看有哪些知识包、再决定加载哪个时。不要用于读取 skill 正文（用 load_skill）。",
        "input_schema": {"type": "object", "properties": {}, "required": []}
    },
]
