"""
s09: Memory System (记忆系统)

核心: 不是所有信息都该进入 memory; 只有跨会话仍然有价值的信息, 才值得留下。

设计要点:
  - 4 类 memory:
      user      (用户偏好, 几乎总是 private)
      feedback  (用户明确纠正, 默认 private)
      project   (不易从代码看出的项目约定, 通常 team)
      reference (外部资源指针, 通常 team)
  - 一条 memory 一个文件: .memory/<name>.md
  - frontmatter: {name, description, type}
  - 索引文件: .memory/MEMORY.md
  - 持久化到 workspace/.memory/
  - 加载时拼成 memory section 注入 system prompt
  - 提供 save_memory / list_memories / load_all 工具
"""
import re
from datetime import datetime
from pathlib import Path

from .skill import parse_frontmatter  # 复用 frontmatter 解析


# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

MEMORY_TYPES = ("user", "feedback", "project", "reference")

# 安全文件名: 只允许字母数字 + 下划线 + 连字符
SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def safe_name(name: str) -> str:
    """清理名称, 去掉不安全字符."""
    cleaned = SAFE_NAME_RE.sub("_", name).strip("_")
    if not cleaned:
        raise ValueError(f"无效的 memory 名称: {name!r}")
    return cleaned.lower()


# ---------------------------------------------------------------------------
# MemoryStore
# ---------------------------------------------------------------------------

class MemoryStore:
    """记忆存储.

    文件结构:
        <memory_dir>/
            MEMORY.md                    # 索引
            <name>.md                    # 单条 memory
                ---
                name: <name>
                description: <desc>
                type: <user|feedback|project|reference>
                ---

                <content>
    """

    def __init__(self, memory_dir: str = ".memory"):
        self.memory_dir = Path(memory_dir)
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.memory_dir / "MEMORY.md"
        self._memories: dict[str, dict] = {}  # name -> {meta, body, path}
        self._load_all()

    # ---------- 加载 ----------

    def _load_all(self):
        """从磁盘加载所有 memory 文件."""
        self._memories.clear()
        for path in sorted(self.memory_dir.glob("*.md")):
            if path.name == "MEMORY.md":
                continue
            text = path.read_text(encoding="utf-8")
            meta, body = parse_frontmatter(text)
            name = meta.get("name") or path.stem
            self._memories[name] = {
                "meta": meta,
                "body": body.strip(),
                "path": path,
            }

    def list_memories(self) -> list[dict]:
        """列出所有 memory 的元信息 (不含正文)."""
        return [
            {**m["meta"], "path": str(m["path"])}
            for m in self._memories.values()
        ]

    def get(self, name: str) -> dict | None:
        """获取单条 memory 完整内容."""
        m = self._memories.get(name)
        if not m:
            return None
        return {**m["meta"], "body": m["body"], "path": str(m["path"])}

    def __contains__(self, name: str) -> bool:
        return name in self._memories

    def __len__(self) -> int:
        return len(self._memories)

    # ---------- 保存 ----------

    def save(self, name: str, description: str, mem_type: str,
             content: str) -> dict:
        """保存一条 memory.

        Returns: 保存后的 memory 记录 dict
        Raises: ValueError 当参数不合法
        """
        if mem_type not in MEMORY_TYPES:
            raise ValueError(f"无效的 type: {mem_type}, 应为 {MEMORY_TYPES}")

        safe = safe_name(name)
        now = datetime.now().isoformat(timespec="seconds")

        meta = {
            "name": safe,
            "description": description,
            "type": mem_type,
            "created": now,
        }
        text = (
            f"---\n"
            f"name: {safe}\n"
            f"description: {description}\n"
            f"type: {mem_type}\n"
            f"created: {now}\n"
            f"---\n\n"
            f"{content.strip()}\n"
        )
        path = self.memory_dir / f"{safe}.md"
        path.write_text(text, encoding="utf-8")

        # 重新加载 (会更新内存缓存)
        self._load_all()
        # 重建索引
        self._rebuild_index()

        return {**meta, "body": content, "path": str(path)}

    def delete(self, name: str) -> bool:
        """删除一条 memory."""
        m = self._memories.get(name)
        if not m:
            return False
        m["path"].unlink()
        self._load_all()
        self._rebuild_index()
        return True

    # ---------- 索引 ----------

    def _rebuild_index(self):
        """重建 MEMORY.md 索引文件."""
        lines = ["# Memory Index", ""]
        if not self._memories:
            lines.append("（暂无 memory）")
        else:
            for m in self._memories.values():
                name = m["meta"].get("name", "?")
                desc = m["meta"].get("description", "")
                mtype = m["meta"].get("type", "?")
                lines.append(f"- **{name}** [{mtype}]: {desc}")
        self.index_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # ---------- 渲染成 section (注入 system prompt) ----------

    def render_section(self) -> str:
        """渲染为可注入 system prompt 的 memory 段.

        如果没有 memory, 返回空字符串.
        """
        if not self._memories:
            return ""

        lines = [
            "\n\n# Long-term Memory",
            "以下信息跨会话仍然有效. 仅作方向提示, 不替代当前实际观察.",
            "",
        ]
        for m in self._memories.values():
            meta = m["meta"]
            lines.append(
                f"- **{meta.get('name', '?')}** "
                f"[{meta.get('type', '?')}] "
                f"{meta.get('description', '')}"
            )
        lines.append("")
        lines.append("如需查看完整内容, 调用 `get_memory(name=...)`.")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 工具 schemas
# ---------------------------------------------------------------------------

MEMORY_TOOLS = [
    {
        "name": "save_memory",
        "description": "保存一条长期记忆. 适合保存用户偏好、明确反馈、项目约定、外部资源指针等"
                       "跨会话仍有价值的信息. 不要存当前任务状态、代码结构、密钥等易过时内容.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "记忆名字 (a-z, 0-9, _, -)"},
                "description": {"type": "string", "description": "一句话说明这条记忆是什么"},
                "type": {
                    "type": "string",
                    "enum": ["user", "feedback", "project", "reference"],
                    "description": "记忆类型: user/feedback/project/reference"
                },
                "content": {"type": "string", "description": "记忆正文"}
            },
            "required": ["name", "description", "type", "content"]
        }
    },
    {
        "name": "get_memory",
        "description": "获取一条长期记忆的完整内容.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"}
            },
            "required": ["name"]
        }
    },
    {
        "name": "list_memories",
        "description": "列出所有长期记忆 (name + description + type, 不含正文).",
        "input_schema": {"type": "object", "properties": {}}
    },
    {
        "name": "delete_memory",
        "description": "删除一条长期记忆 (不再跨会话使用).",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"}
            },
            "required": ["name"]
        }
    },
]
