"""
s10a: Message & Prompt Pipeline (消息与提示词管道)

核心: system prompt 很重要, 但它不是模型完整输入的全部。

设计要点:
  - 4 类输入来源:
      1. system prompt blocks (s10) - 稳定规则/工具/记忆/CLAUDE.md/dynamic
      2. messages - 用户/助手/tool_result 对话流
      3. attachments - 大块但可选的补充信息 (memory body / hook output)
      4. reminders - 当前轮临时提醒 (s03 失活提醒, s13 后台通知)
  - 3 层边界:
      - 长期稳定 -> system prompt
      - 当前轮上下文 -> messages 流
      - 大块可选 -> attachments
  - normalize 阶段:
      1. 剥离内部字段
      2. tool_use / tool_result 配对
      3. 合并连续同角色

API payload 最终结构:
  {
      "system": "<6 段拼接的 prompt>",
      "messages": [{...}, ...],   # 规范化 + attachment + reminder
      "tools": [...]
  }
"""
import copy
from typing import Optional


# ---------------------------------------------------------------------------
# 内部字段: 不应该发给模型
# ---------------------------------------------------------------------------

# message 列表里这些 key 是内部元数据, 应该剥离
INTERNAL_KEYS = {"_internal", "_source", "_timestamp", "_trace"}


# ---------------------------------------------------------------------------
# Normalize 阶段
# ---------------------------------------------------------------------------

def _strip_internal_fields(msg: dict) -> dict:
    """剥离 message 里的内部字段. 保留 role + content."""
    clean = {"role": msg["role"]}
    content = msg.get("content", "")

    if isinstance(content, str):
        clean["content"] = content
    elif isinstance(content, list):
        clean_content = []
        for block in content:
            if not isinstance(block, dict):
                continue
            clean_content.append({
                k: v for k, v in block.items()
                if k not in INTERNAL_KEYS
            })
        clean["content"] = clean_content
    else:
        clean["content"] = content

    return clean


def _ensure_tool_result_paired(messages: list) -> list:
    """为缺失 tool_result 的 tool_use 补齐占位, 避免 400 错误."""
    # 收集已有 tool_result id
    existing = set()
    for m in messages:
        if isinstance(m.get("content"), list):
            for block in m["content"]:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    existing.add(block.get("tool_use_id"))

    # 找出缺失配对的 tool_use
    out = list(messages)
    for m in messages:
        if m.get("role") == "assistant" and isinstance(m.get("content"), list):
            for block in m["content"]:
                if (isinstance(block, dict)
                        and block.get("type") == "tool_use"
                        and block.get("id") not in existing):
                    # 补齐占位
                    out.append({
                        "role": "user",
                        "content": [{
                            "type": "tool_result",
                            "tool_use_id": block["id"],
                            "content": "(cancelled)",
                        }],
                    })
    return out


def _merge_consecutive_same_role(messages: list) -> list:
    """合并连续同角色消息, 满足 API 'user/assistant 严格交替' 约束."""
    if not messages:
        return []

    merged = [copy.deepcopy(messages[0])]
    for msg in messages[1:]:
        prev = merged[-1]
        if msg["role"] == prev["role"]:
            # 合并 content
            prev_content = prev["content"]
            curr_content = msg["content"]
            if isinstance(prev_content, str):
                prev_content = [{"type": "text", "text": prev_content}]
            if isinstance(curr_content, str):
                curr_content = [{"type": "text", "text": curr_content}]
            prev["content"] = prev_content + curr_content
        else:
            merged.append(copy.deepcopy(msg))
    return merged


def normalize_messages(messages: list) -> list:
    """规范化消息列表, 满足 API 3 条硬性约束.

    1. 剥离内部字段
    2. tool_use 必须配对 tool_result
    3. 合并连续同角色消息
    """
    if not messages:
        return []
    stripped = [_strip_internal_fields(m) for m in messages]
    paired = _ensure_tool_result_paired(stripped)
    merged = _merge_consecutive_same_role(paired)
    return merged


# ---------------------------------------------------------------------------
# Attachment 阶段: 把大块可选信息注入
# ---------------------------------------------------------------------------

def attach_memory_attachments(messages: list, memory_attachments: list[dict]) -> list:
    """把 memory attachments 作为 user 消息注入.

    memory_attachments: [{"name": ..., "body": ...}, ...]
    """
    if not memory_attachments:
        return list(messages)

    lines = ["# Memory Attachments (按需参考)", ""]
    for m in memory_attachments:
        lines.append(f"## {m['name']}")
        lines.append(m.get("body", "").strip())
        lines.append("")

    return list(messages) + [{
        "role": "user",
        "content": "\n".join(lines).rstrip(),
    }]


# ---------------------------------------------------------------------------
# Reminder 阶段: 当前轮临时提醒
# ---------------------------------------------------------------------------

def append_reminders(messages: list, reminders: list[str]) -> list:
    """在 messages 末尾追加 reminder.

    reminders: ["todo 3 轮没更新", "后台任务 pytest 完成", ...]
    """
    if not reminders:
        return list(messages)

    text = "# Reminders (本轮临时)\n\n" + "\n".join(f"- {r}" for r in reminders)
    return list(messages) + [{"role": "user", "content": text}]


# ---------------------------------------------------------------------------
# 完整 messages 管道
# ---------------------------------------------------------------------------

def build_messages(
    raw_messages: list,
    attachments: Optional[list[dict]] = None,
    reminders: Optional[list[str]] = None,
) -> list:
    """完整 messages 管道: normalize -> attachment -> reminder.

    返回发往 API 的最终 messages 列表.
    """
    msgs = normalize_messages(raw_messages)
    msgs = attach_memory_attachments(msgs, attachments or [])
    msgs = append_reminders(msgs, reminders or [])
    return msgs


# ---------------------------------------------------------------------------
# 完整 API payload
# ---------------------------------------------------------------------------

def build_api_payload(
    system_prompt: str,
    raw_messages: list,
    tools: list[dict],
    attachments: Optional[list[dict]] = None,
    reminders: Optional[list[str]] = None,
    model: str = "",
    max_tokens: int = 2048,
) -> dict:
    """组装最终发给 API 的 payload.

    3 个并列输入面:
      - system: 6 段 pipeline 拼好的 system prompt
      - messages: 规范化 + attachment + reminder 后的消息流
      - tools: 工具列表
    """
    return {
        "model": model,
        "max_tokens": max_tokens,
        "system": system_prompt,
        "messages": build_messages(raw_messages, attachments, reminders),
        "tools": tools,
    }


# ---------------------------------------------------------------------------
# 边界判断辅助
# ---------------------------------------------------------------------------

def belongs_in_prompt(content_kind: str) -> bool:
    """简单判断: 这种内容更适合放在 system prompt 还是 messages 流.

    教学版用, 实际判断由调用方决定.
    """
    STABLE = {"core", "tools_list", "skills_list", "memory_manifest", "claude_md", "identity"}
    return content_kind in STABLE


def belongs_in_message(content_kind: str) -> bool:
    """更适合放在 message 流."""
    VOLATILE = {"tool_result", "reminder", "hook_inject", "current_round_context"}
    return content_kind in VOLATILE
