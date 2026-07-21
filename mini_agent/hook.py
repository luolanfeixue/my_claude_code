"""
s08: Hook System (Hook 系统)

核心: 不改主循环代码, 也能在关键时机插入额外行为。

设计要点:
  - HookEvent: {name, payload}
  - HookResult: {exit_code, message}
  - HookRunner: 统一调度, 不知道每个 hook 细节
  - 教学版 3 个事件:
      SessionStart / PreToolUse / PostToolUse
  - 统一返回约定 (exit_code):
      0 = 正常继续
      1 = 阻止当前动作
      2 = 注入一条补充消息, 再继续
  - "一个事件对应一组处理函数" 的最小结构
  - "谁先返回阻止/注入, 谁就优先" 的简单调度

主循环 vs hook 的边界:
  - 主循环: 知道事件名, 不知道每个 hook 怎么实现
  - hook runner: 知道怎么调扩展逻辑, 不知道主循环的完整状态
"""
from collections import defaultdict
from typing import Callable


# ---------------------------------------------------------------------------
# 退出码常量
# ---------------------------------------------------------------------------

EXIT_CONTINUE = 0    # 正常继续
EXIT_BLOCK = 1       # 阻止当前动作
EXIT_INJECT = 2      # 注入一条补充消息, 再继续


# ---------------------------------------------------------------------------
# HookResult 工厂函数
# ---------------------------------------------------------------------------

def ok(message: str = "") -> dict:
    """正常继续, 可选携带补充消息 (会被忽略, 用 inject 才会注入)."""
    return {"exit_code": EXIT_CONTINUE, "message": message}


def block(message: str) -> dict:
    """阻止当前动作, message 是给用户的拒绝原因."""
    return {"exit_code": EXIT_BLOCK, "message": message}


def inject(message: str) -> dict:
    """注入一条补充消息, 再继续."""
    return {"exit_code": EXIT_INJECT, "message": message}


# ---------------------------------------------------------------------------
# HookEvent 工厂
# ---------------------------------------------------------------------------

def make_event(name: str, **payload) -> dict:
    """构造一个 HookEvent."""
    return {"name": name, "payload": payload}


# ---------------------------------------------------------------------------
# HookRunner
# ---------------------------------------------------------------------------

class HookRunner:
    """Hook 统一调度器.

    注册: register(event_name, handler)
    运行: run(event_name, payload) -> HookResult

    调度规则 (教学版简化):
      - 一个事件可以挂多个 handler, 按注册顺序执行
      - 谁先返回 block/inject (exit_code 1/2), 谁就优先
      - 一旦有 handler 返回 1 或 2, 立即短路返回
    """

    def __init__(self):
        self._hooks: dict[str, list[Callable]] = defaultdict(list)

    # ---------- 注册 ----------

    def register(self, event_name: str, handler: Callable) -> None:
        """注册一个 hook handler 到指定事件.

        handler 签名: handler(payload: dict) -> HookResult
        """
        if event_name not in (
            "SessionStart", "PreToolUse", "PostToolUse",
        ):
            raise ValueError(f"未知事件: {event_name}")
        self._hooks[event_name].append(handler)

    def unregister(self, event_name: str, handler: Callable) -> None:
        if handler in self._hooks.get(event_name, []):
            self._hooks[event_name].remove(handler)

    def clear(self, event_name: str = None) -> None:
        """清空某事件或全部 hook."""
        if event_name:
            self._hooks[event_name] = []
        else:
            self._hooks.clear()

    # ---------- 运行 ----------

    def run(self, event_name: str, payload: dict) -> dict:
        """触发一个事件, 收集所有 handler 的结果.

        返回 HookResult: {"exit_code": int, "message": str}
        - exit_code=1 立即返回 (block)
        - exit_code=2 立即返回 (inject)
        - exit_code=0 全部 handler 都 ok 才返回
        """
        for handler in self._hooks.get(event_name, []):
            try:
                result = handler(payload)
            except Exception as e:
                # hook 异常不应该阻塞主循环, 记为继续
                return ok(f"[hook {event_name} error: {e}]")

            if result["exit_code"] == EXIT_BLOCK:
                return result
            if result["exit_code"] == EXIT_INJECT:
                return result

        return ok()

    # ---------- 查询 ----------

    def hooks_for(self, event_name: str) -> list[Callable]:
        return list(self._hooks.get(event_name, []))

    def __contains__(self, event_name: str) -> bool:
        return event_name in self._hooks


# ---------------------------------------------------------------------------
# 内置示例 hook
# ---------------------------------------------------------------------------

def make_session_start_logger(name: str = "MiniAgent") -> Callable:
    """内置 hook: SessionStart 时打印欢迎信息."""
    def handler(payload: dict) -> dict:
        print(f"[Hook:SessionStart] 欢迎, 当前 agent: {name}")
        return ok()
    return handler


def make_post_tool_audit_logger() -> Callable:
    """内置 hook: PostToolUse 时打印工具结果摘要."""
    def handler(payload: dict) -> dict:
        tool = payload.get("tool_name", "?")
        out = payload.get("output", "")
        preview = (out[:50] + "...") if isinstance(out, str) and len(out) > 50 else out
        print(f"[Hook:PostToolUse] {tool} -> {preview}")
        return ok()
    return handler


def make_pre_tool_sensitive_guard(tools: set, message: str = None) -> Callable:
    """内置 hook: PreToolUse 时对敏感工具做额外检查.

    这与 s07 PermissionSystem 不重复: 这里是 hook 层, 适合运行时定制;
    那里是系统层, 适合策略管理.
    """
    msg = message or "hook 层拦截: 该工具当前不可用"
    def handler(payload: dict) -> dict:
        if payload.get("tool_name") in tools:
            return block(msg)
        return ok()
    return handler
