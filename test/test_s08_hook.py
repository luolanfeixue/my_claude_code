"""
测试 s08: Hook System。
直接运行: cd my_agent && python3 test_s08_hook.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_agent.hook import (
    HookRunner, ok, block, inject, make_event,
    EXIT_CONTINUE, EXIT_BLOCK, EXIT_INJECT,
    make_session_start_logger, make_post_tool_audit_logger,
    make_pre_tool_sensitive_guard,
)


def test_unified_return():
    """测试 3 种返回: ok / block / inject"""
    print("=" * 60)
    print("测试: 统一返回约定 (0/1/2)")
    print("=" * 60)

    assert ok()["exit_code"] == 0
    assert ok("继续")["exit_code"] == 0
    assert block("危险")["exit_code"] == 1
    assert inject("补充")["exit_code"] == 2
    print("  ok()      -> exit_code=0  继续")
    print("  block()   -> exit_code=1  阻止")
    print("  inject()  -> exit_code=2  注入补充")
    print("✅ 3 种返回工厂正常")
    print()


def test_register_and_run():
    """测试 hook 注册和触发"""
    print("=" * 60)
    print("测试: HookRunner 注册与触发")
    print("=" * 60)

    runner = HookRunner()
    log = []

    runner.register("SessionStart", lambda p: (log.append(("start", p)), ok())[1])
    runner.register("PreToolUse", lambda p: (log.append(("pre", p["tool_name"])), ok())[1])
    runner.register("PostToolUse", lambda p: (log.append(("post", p["tool_name"])), ok())[1])

    # 触发 3 个事件
    r1 = runner.run("SessionStart", {"agent": "alice"})
    assert r1["exit_code"] == 0
    r2 = runner.run("PreToolUse", {"tool_name": "read_file", "input": {}})
    assert r2["exit_code"] == 0
    r3 = runner.run("PostToolUse", {"tool_name": "read_file", "output": "hello"})
    assert r3["exit_code"] == 0

    assert ("start", {"agent": "alice"}) in log
    assert ("pre", "read_file") in log
    assert ("post", "read_file") in log
    print(f"  3 个事件触发, log 长度: {len(log)}")
    print("✅ 注册与触发正常")
    print()


def test_short_circuit():
    """测试短路: block/inject 优先级最高"""
    print("=" * 60)
    print("测试: 短路规则 (block/inject 优先)")
    print("=" * 60)

    runner = HookRunner()
    log = []

    # 第一个 handler 放行, 第二个 block, 第三个应该不被执行
    runner.register("PreToolUse", lambda p: (log.append("h1"), ok())[1])
    runner.register("PreToolUse", lambda p: (log.append("h2"), block("阻断"))[1])
    runner.register("PreToolUse", lambda p: (log.append("h3"), ok())[1])

    r = runner.run("PreToolUse", {"tool_name": "x"})
    assert r["exit_code"] == 1
    assert r["message"] == "阻断"
    # h1 和 h2 都被执行 (h1 不会短路), h3 没执行
    assert log == ["h1", "h2"]
    print(f"  h1 (ok) -> h2 (block) -> h3 未执行")
    print(f"  实际 log: {log}")
    print("✅ 短路规则: 一旦遇到 block/inject 立即返回")
    print()


def test_multiple_handlers():
    """测试一个事件挂多个 handler"""
    print("=" * 60)
    print("测试: 多个 handler 顺序执行")
    print("=" * 60)

    runner = HookRunner()
    counter = {"n": 0}

    def h1(p):
        counter["n"] += 1
        return ok(f"h1:{counter['n']}")

    def h2(p):
        counter["n"] += 1
        return ok(f"h2:{counter['n']}")

    runner.register("PostToolUse", h1)
    runner.register("PostToolUse", h2)

    r = runner.run("PostToolUse", {"tool_name": "x"})
    # 都是 ok, 最后返回第一个 (但这里都是 ok, 所以返回 h1 的 message)
    assert r["exit_code"] == 0
    assert counter["n"] == 2
    print(f"  2 个 handler 都执行了, n={counter['n']}")
    print("✅ 多个 handler 全部执行 (都 ok 时)")
    print()


def test_hook_error_safety():
    """测试 hook 异常不应该阻塞主循环"""
    print("=" * 60)
    print("测试: hook 异常安全")
    print("=" * 60)

    runner = HookRunner()

    def bad_hook(p):
        raise ValueError("boom")

    runner.register("PreToolUse", bad_hook)
    r = runner.run("PreToolUse", {"tool_name": "x"})
    # 异常被吞掉, 返回 ok + 错误消息
    assert r["exit_code"] == 0
    assert "error" in r["message"]
    print(f"  hook 抛异常时: {r}")
    print("✅ 异常不阻塞主循环")
    print()


def test_builtin_hooks():
    """测试内置示例 hook"""
    print("=" * 60)
    print("测试: 内置 hook 工厂")
    print("=" * 60)

    runner = HookRunner()
    runner.register("SessionStart", make_session_start_logger("test-agent"))
    runner.register("PostToolUse", make_post_tool_audit_logger())
    runner.register("PreToolUse", make_pre_tool_sensitive_guard({"rm_rf", "sudo"}))

    r1 = runner.run("SessionStart", {})
    assert r1["exit_code"] == 0
    print("  SessionStart: 打印欢迎")

    r2 = runner.run("PreToolUse", {"tool_name": "read_file"})
    assert r2["exit_code"] == 0  # read_file 不在敏感列表

    r3 = runner.run("PreToolUse", {"tool_name": "sudo"})
    assert r3["exit_code"] == 1  # sudo 被拦截
    print(f"  sensitive_guard: read_file={r2['exit_code']}, sudo={r3['exit_code']}")

    r4 = runner.run("PostToolUse", {"tool_name": "read_file", "output": "hi"})
    assert r4["exit_code"] == 0
    print("  PostToolUse: 打印审计日志")
    print("✅ 内置 hook 工厂正常")
    print()


def test_integration_with_agent():
    """测试整合: MiniAgent 自动挂载 hook runner"""
    print("=" * 60)
    print("测试: MiniAgent 整合")
    print("=" * 60)

    import shutil
    test_dir = "test_s08_dir"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()

    from mini_agent.agent import MiniAgent
    agent = MiniAgent(workspace=test_dir, permission_mode="default",
                      permissions_path=f"{test_dir}/.perm.json")

    # 验证挂载
    assert agent.ctx.hook_runner is not None
    print("  MiniAgent 挂载 HookRunner: ✓")

    # 注册一个会拦截的 hook
    log = []
    def block_calculator(p):
        log.append("blocked")
        return block("自定义: calculator 工具被禁止")

    agent.ctx.hook_runner.register("PreToolUse", block_calculator)

    # 模拟工具执行 (构造一个 fake block)
    from types import SimpleNamespace
    fake_block = SimpleNamespace(
        id="t1", name="calculator", input={"expr": "1+1"}
    )
    from mini_agent.context import TrackedTool
    tracked = TrackedTool(fake_block)
    result = agent._execute_single_tool(tracked)
    assert "HOOK_BLOCKED" in result["content"]
    assert log == ["blocked"]
    print(f"  PreToolUse hook 拦截 calculator: {result['content']}")
    print("✅ Hook 拦截正常")

    # 验证 log 中 trace 包含 hook 决策
    trace_log = agent.trace.path.read_text()
    assert "hook" in trace_log.lower()
    print("✅ trace 日志记录 hook 决策")

    shutil.rmtree(test_dir)
    print()


if __name__ == "__main__":
    test_unified_return()
    test_register_and_run()
    test_short_circuit()
    test_multiple_handlers()
    test_hook_error_safety()
    test_builtin_hooks()
    test_integration_with_agent()
    print("=" * 60)
    print("全部 s08 测试通过 ✅")
    print("=" * 60)
