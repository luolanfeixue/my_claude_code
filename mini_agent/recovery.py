"""
s11: Error Recovery (错误恢复)

核心: 错误不是例外, 而是主循环必须预留出来的一条正常分支。

设计要点:
  - 3 类问题:
      1. 输出被截断 (max_tokens)
      2. 上下文太长 (prompt too long)
      3. 临时连接失败 (timeout / rate limit / 5xx)
  - 3 条恢复路径:
      1. continue: 注入续写提示, 再试
      2. compact:  压缩旧上下文, 再试
      3. backoff:  等一会儿, 再试
  - RecoveryState: 每种路径各算各的预算, 防止无限循环
  - auto_compact: 教学版简化: 保留最近 N 条 + 加摘要标记

主循环接法:
  1. 调模型 (可能抛异常)
  2. 异常 -> 走 transport 恢复路径
  3. 响应 -> 检查 stop_reason
       - max_tokens: 续写
       - prompt_too_long: 压缩
       - 其他: 正常处理
"""
import random
import time
from typing import Optional


# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

# 续写提示: 明确告诉模型不要重来/不要重复
CONTINUE_MESSAGE = (
    "Output limit hit. Continue directly from where you stopped. "
    "Do not restart or repeat."
)

# 压缩后的开场白: 告诉模型这是续场
COMPACT_PREFIX = (
    "[Compacted Summary] 前文已被压缩. 请基于此摘要继续工作, "
    "不要向用户重新提问已知信息."
)

# 默认预算
DEFAULT_MAX_CONTINUE = 3
DEFAULT_MAX_COMPACT = 2
DEFAULT_MAX_BACKOFF = 3

# 错误关键词 (用于 choose_recovery 分类)
CONTEXT_TOO_LONG_KEYWORDS = [
    "prompt is too long", "context length", "maximum context",
    "context window", "too many tokens",
]
TRANSPORT_ERROR_KEYWORDS = [
    "timeout", "timed out", "rate limit", "rate_limit", "too many requests",
    "connection", "connection reset", "unavailable", "service unavailable",
    "internal server error", "502", "503", "504", "overloaded",
]


# ---------------------------------------------------------------------------
# RecoveryState
# ---------------------------------------------------------------------------

class RecoveryState:
    """每种恢复路径各算各的预算."""

    def __init__(self, max_continue=DEFAULT_MAX_CONTINUE,
                 max_compact=DEFAULT_MAX_COMPACT,
                 max_backoff=DEFAULT_MAX_BACKOFF):
        self.max_continue = max_continue
        self.max_compact = max_compact
        self.max_backoff = max_backoff

        self.continuation_attempts = 0
        self.compact_attempts = 0
        self.transport_attempts = 0

    def is_exhausted(self) -> bool:
        """所有路径都耗尽时返回 True."""
        return (self.continuation_attempts >= self.max_continue
                and self.compact_attempts >= self.max_compact
                and self.transport_attempts >= self.max_backoff)

    def reset_transport(self):
        """成功一次后重置 transport 计数 (说明网络已恢复)."""
        self.transport_attempts = 0

    def describe(self) -> str:
        return (
            f"continue={self.continuation_attempts}/{self.max_continue}, "
            f"compact={self.compact_attempts}/{self.max_compact}, "
            f"backoff={self.transport_attempts}/{self.max_backoff}"
        )


# ---------------------------------------------------------------------------
# 错误分类
# ---------------------------------------------------------------------------

def _contains_any(text: str, keywords: list[str]) -> bool:
    if not text:
        return False
    text_lower = text.lower()
    return any(kw.lower() in text_lower for kw in keywords)


def choose_recovery(stop_reason: Optional[str],
                     error_text: Optional[str]) -> dict:
    """根据 stop_reason / 异常文本决定恢复路径.

    Returns: {"kind": "continue"|"compact"|"backoff"|"fail",
              "reason": "..."}
    """
    # 1. 输出被截断 (来自 stop_reason)
    if stop_reason == "max_tokens":
        return {"kind": "continue", "reason": "output truncated (max_tokens)"}

    # 2. 上下文过长 (来自异常文本)
    if error_text and _contains_any(error_text, CONTEXT_TOO_LONG_KEYWORDS):
        return {"kind": "compact", "reason": f"context too long: {error_text[:80]}"}

    # 3. 临时连接失败
    if error_text and _contains_any(error_text, TRANSPORT_ERROR_KEYWORDS):
        return {"kind": "backoff", "reason": f"transient: {error_text[:80]}"}

    return {
        "kind": "fail",
        "reason": (f"unknown/non-recoverable: "
                   f"stop_reason={stop_reason}, error={error_text[:80] if error_text else 'none'}")
    }


# ---------------------------------------------------------------------------
# 退避策略
# ---------------------------------------------------------------------------

def backoff_delay(attempt: int, base: float = 1.0, cap: float = 30.0) -> float:
    """指数退避 + 随机抖动.

    attempt=0 -> base * 1 + jitter
    attempt=1 -> base * 2 + jitter
    attempt=2 -> base * 4 + jitter
    ...
    上限 cap
    """
    exp = min(base * (2 ** attempt), cap)
    return exp + random.uniform(0, 1)


# ---------------------------------------------------------------------------
# 续写路径
# ---------------------------------------------------------------------------

def apply_continue(messages: list) -> list:
    """路径 1: 注入续写提示, 准备下一轮."""
    return list(messages) + [{
        "role": "user",
        "content": CONTINUE_MESSAGE,
    }]


# ---------------------------------------------------------------------------
# 压缩路径 (教学版简化)
# ---------------------------------------------------------------------------

def auto_compact(messages: list, keep_last: int = 6) -> list:
    """路径 2: 压缩旧上下文.

    教学版简化: 保留最近 keep_last 条, 前面拼一个摘要占位符.
    生产系统应调 LLM 生成真正的摘要.

    Returns: 压缩后的 messages
    """
    if len(messages) <= keep_last:
        return list(messages)

    kept = messages[-keep_last:]
    dropped_count = len(messages) - keep_last
    summary_msg = {
        "role": "user",
        "content": (
            f"{COMPACT_PREFIX}\n"
            f"本次会话中前面 {dropped_count} 条消息已被省略. "
            f"保留最近 {keep_last} 条继续对话."
        ),
    }
    # 压缩后应确保 role 交替: 摘要用 user 开头
    return [summary_msg] + list(kept)


# ---------------------------------------------------------------------------
# 恢复决策执行器
# ---------------------------------------------------------------------------

def execute_recovery(decision: dict, state: RecoveryState,
                     messages: list) -> tuple[Optional[list], bool]:
    """根据 decision 执行恢复动作.

    Returns: (new_messages or None, should_retry)
      - (new_messages, True)  -> 已修改 messages, 主循环应 retry
      - (None, True)           -> 等待 (backoff) 后 retry
      - (None, False)          -> 不可恢复, 主循环应 break
    """
    kind = decision["kind"]
    reason = decision["reason"]

    if kind == "continue":
        if state.continuation_attempts >= state.max_continue:
            print(f"[Recovery] continue 预算耗尽 ({state.continuation_attempts}/{state.max_continue})")
            return None, False
        state.continuation_attempts += 1
        print(f"[Recovery] continue ({state.continuation_attempts}/{state.max_continue}): {reason}")
        return apply_continue(messages), True

    if kind == "compact":
        if state.compact_attempts >= state.max_compact:
            print(f"[Recovery] compact 预算耗尽 ({state.compact_attempts}/{state.max_compact})")
            return None, False
        state.compact_attempts += 1
        print(f"[Recovery] compact ({state.compact_attempts}/{state.max_compact}): {reason}")
        return auto_compact(messages), True

    if kind == "backoff":
        if state.transport_attempts >= state.max_backoff:
            print(f"[Recovery] backoff 预算耗尽 ({state.transport_attempts}/{state.max_backoff})")
            return None, False
        state.transport_attempts += 1
        delay = backoff_delay(state.transport_attempts - 1)
        print(f"[Recovery] backoff ({state.transport_attempts}/{state.max_backoff}): "
              f"sleep {delay:.2f}s - {reason}")
        time.sleep(delay)
        return None, True  # 不修改 messages, 但要 retry

    # kind == "fail" 或未知
    print(f"[Recovery] FAIL: {reason}")
    return None, False
