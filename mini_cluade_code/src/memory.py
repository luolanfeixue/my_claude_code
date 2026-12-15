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
from .context_engine import score_relevance  # 14·07: 复用相关性打分做记忆搜索
from .injection_guard import find_injection  # 14·27: 记忆写入护栏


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
            # 14·07: 引用字段 (旧文件无则给默认), turn_id 归一为 int
            meta.setdefault("session_id", "s0")
            try:
                meta["turn_id"] = int(meta.get("turn_id", 0))
            except (TypeError, ValueError):
                meta["turn_id"] = 0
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

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        """14·07: 按相关性搜索记忆 (MemGPT archival_memory_search 的本地版)。

        复用 context_engine.score_relevance 对 name+description+body 打分,
        取 score>0 的 top_k。每条带 score 与引用字段 session_id/turn_id, 便于溯源。
        不知道精确 name 时也能找到事实 (补 get_memory 只能按名精确查的缺口)。
        """
        records, texts = [], []
        for m in self._memories.values():
            meta = m["meta"]
            records.append(m)
            texts.append(" ".join([
                meta.get("name", ""), meta.get("description", ""), m["body"],
            ]))
        scores = score_relevance(query, texts)
        scored = [(s, m) for s, m in zip(scores, records) if s > 0]
        scored.sort(key=lambda x: -x[0])
        return [
            {**m["meta"], "body": m["body"], "path": str(m["path"]), "score": s}
            for s, m in scored[:top_k]
        ]

    def __contains__(self, name: str) -> bool:
        return name in self._memories

    def __len__(self) -> int:
        return len(self._memories)

    # ---------- 保存 ----------

    def save(self, name: str, description: str, mem_type: str,
             content: str, session_id: str = "s0", turn_id: int = 0) -> dict:
        """保存一条 memory.

        14·07: 新增引用字段 session_id / turn_id, 记录这条记忆来自哪个会话哪一轮,
        便于检索后溯源 (citation)。旧调用不传则用默认值, 向后兼容。

        Returns: 保存后的 memory 记录 dict
        Raises: ValueError 当参数不合法
        """
        if mem_type not in MEMORY_TYPES:
            raise ValueError(f"无效的 type: {mem_type}, 应为 {MEMORY_TYPES}")

        # 14·27: 记忆写入护栏 — 被投毒的记忆会在下次会话被重新读入, 所以写入时就拒绝
        hits = find_injection(f"{description}\n{content}")
        if hits:
            raise ValueError(
                f"记忆写入被拒绝: 检测到疑似注入内容 {hits[0]!r} (记忆写入护栏)")

        safe = safe_name(name)
        now = datetime.now().isoformat(timespec="seconds")

        meta = {
            "name": safe,
            "description": description,
            "type": mem_type,
            "created": now,
            "session_id": session_id,
            "turn_id": int(turn_id),
        }
        text = (
            f"---\n"
            f"name: {safe}\n"
            f"description: {description}\n"
            f"type: {mem_type}\n"
            f"created: {now}\n"
            f"session_id: {session_id}\n"
            f"turn_id: {int(turn_id)}\n"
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
        "description": "保存一条长期记忆到磁盘 (按 name 存为 .memory/<name>.md；同名会直接覆盖，可用于更新已有记忆). 用于保存用户偏好、明确反馈、项目约定、外部资源指针等跨会话仍有价值的信息时. 不要用于存当前任务状态、代码结构、密钥等易过时或敏感内容，也不要用于会话内临时计划 (用 todo).",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "记忆名字 (只允许 a-z, 0-9, _, -；其他字符会被替换为 _ 并转小写)；同名覆盖旧记忆"},
                "description": {"type": "string", "description": "一句话说明这条记忆是什么"},
                "type": {
                    "type": "string",
                    "enum": ["user", "feedback", "project", "reference"],
                    "description": "记忆类型: user/feedback/project/reference"
                },
                "content": {"type": "string", "description": "记忆正文（Markdown 文本）"}
            },
            "required": ["name", "description", "type", "content"]
        }
    },
    {
        "name": "get_memory",
        "description": "读取一条长期记忆的完整正文 (按 name 精确查找；不存在时返回 'memory 不存在' 报错). 用于需要某条记忆的具体内容时. 不要用于浏览有哪些记忆 (用 list_memories)、修改记忆 (用 save_memory 同名覆盖).",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "记忆名字（见 list_memories 列出的名称）"}
            },
            "required": ["name"]
        }
    },
    {
        "name": "list_memories",
        "description": "列出所有长期记忆的目录 (name + description + type，不含正文). 用于先看有哪些记忆、再决定读取或删除哪条时. 不要用于读取正文 (用 get_memory)、删除记忆 (用 delete_memory).",
        "input_schema": {"type": "object", "properties": {}, "required": []}
    },
    {
        "name": "delete_memory",
        "description": "删除一条长期记忆 (按 name 删除，name 为 list_memories 列出的名称；删除后无法恢复). 用于用户明确要求删除某条记忆，或某条记忆已确认过时、错误且用户同意删除时. 不要用于修改记忆内容 (用 save_memory 以同名重新保存即可覆盖)、查看记忆正文 (用 get_memory) 或查看有哪些记忆 (用 list_memories).",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "要删除的记忆名字（见 list_memories 列出的名称）"}
            },
            "required": ["name"]
        }
    },
]
