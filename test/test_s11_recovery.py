"""
测试 s11: Error Recovery。
直接运行: cd my_agent && python3 test/test_s11_recovery.py
"""
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_agent.recovery import (
    RecoveryState, choose_recovery, execute_recovery,
    backoff_delay, auto_compact, apply_continue,
    CONTINUE_MESSAGE, COMPACT_PREFIX,
    CONTEXT_TOO_LONG_KEYWORDS, TRANSPORT_ERROR_KEYWORDS,
)


def test_choose_recovery_continue():
    """测试输出截断 → continue"""
    print("=" * 60)
    print("测试: choose_recovery - 输出截断")
    print("=" * 60)

    d = choose_recovery("max_tokens", None)
    assert d["kind"] == "continue"
    assert "max_tokens" in d["reason"]
    print(f"  stop_reason=max_tokens -> {d['kind']}: {d['reason']}")

    # 其他 stop_reason 不走 continue
    d2 = choose_recovery("end_turn", None)
    assert d2["kind"] == "fail"
    print(f"  stop_reason=end_turn -> {d2['kind']}")
    print("✅ continue 分类正确")
    print()


def test_choose_recovery_compact():
    """测试上下文太长 → compact"""
    print("=" * 60)
    print("测试: choose_recovery - 上下文太长")
    print("=" * 60)

    for kw in CONTEXT_TOO_LONG_KEYWORDS:
        d = choose_recovery(None, f"Error: {kw} please reduce input")
        assert d["kind"] == "compact", f"{kw} 应分类为 compact"
    print(f"  关键词 ({len(CONTEXT_TOO_LONG_KEYWORDS)} 个) 全部识别为 compact")
    print("✅ compact 分类正确")
    print()


def test_choose_recovery_backoff():
    """测试临时错误 → backoff"""
    print("=" * 60)
    print("测试: choose_recovery - 临时连接失败")
    print("=" * 60)

    for kw in TRANSPORT_ERROR_KEYWORDS:
        d = choose_recovery(None, f"API error: {kw} please retry")
        assert d["kind"] == "backoff", f"{kw} 应分类为 backoff"
    print(f"  关键词 ({len(TRANSPORT_ERROR_KEYWORDS)} 个) 全部识别为 backoff")
    print("✅ backoff 分类正确")
    print()


def test_choose_recovery_fail():
    """测试未知错误 → fail"""
    print("=" * 60)
    print("测试: choose_recovery - 未知错误")
    print("=" * 60)

    d = choose_recovery(None, "Some random unexpected error")
    assert d["kind"] == "fail"
    print(f"  未知错误 -> {d['kind']}: {d['reason'][:50]}")

    d2 = choose_recovery("end_turn", None)
    assert d2["kind"] == "fail"
    print(f"  stop_reason=end_turn -> {d2['kind']}")
    print("✅ fail 分类正确")
    print()


def test_recovery_state():
    """测试 RecoveryState 预算管理"""
    print("=" * 60)
    print("测试: RecoveryState 预算管理")
    print("=" * 60)

    state = RecoveryState()
    assert state.continuation_attempts == 0
    assert state.compact_attempts == 0
    assert state.transport_attempts == 0
    assert not state.is_exhausted()
    print(f"  初始: {state.describe()}")

    # 跑满 continue 预算
    for _ in range(3):
        execute_recovery(
            {"kind": "continue", "reason": "test"},
            state, [{"role": "user", "content": "x"}]
        )
    assert state.continuation_attempts == 3
    print(f"  3 次 continue 后: {state.describe()}")

    # 再请求应被拒绝 (预算耗尽)
    new_msgs, should_retry = execute_recovery(
        {"kind": "continue", "reason": "test"},
        state, [{"role": "user", "content": "x"}]
    )
    assert not should_retry
    assert new_msgs is None
    print(f"  第 4 次拒绝: should_retry={should_retry}")

    # reset_transport 应清零
    state.transport_attempts = 2
    state.reset_transport()
    assert state.transport_attempts == 0
    print(f"  reset_transport 后: {state.describe()}")
    print("✅ 预算管理正常")
    print()


def test_apply_continue():
    """测试 apply_continue 注入续写消息"""
    print("=" * 60)
    print("测试: apply_continue 注入 CONTINUE_MESSAGE")
    print("=" * 60)

    msgs = [{"role": "user", "content": "x"}]
    out = apply_continue(msgs)
    assert len(out) == 2
    assert out[-1]["content"] == CONTINUE_MESSAGE
    assert "do not restart" in CONTINUE_MESSAGE.lower()
    print(f"  注入消息: {CONTINUE_MESSAGE[:60]}...")
    print("✅ apply_continue 正常")
    print()


def test_auto_compact():
    """测试 auto_compact 压缩"""
    print("=" * 60)
    print("测试: auto_compact 保留最近 N 条")
    print("=" * 60)

    # 10 条消息, keep_last=6
    msgs = [{"role": "user", "content": f"msg-{i}"} for i in range(10)]
    out = auto_compact(msgs, keep_last=6)
    assert len(out) == 7  # 1 summary + 6 kept
    # 第一条应是 summary
    assert "[Compacted Summary]" in out[0]["content"]
    assert "前面 4 条" in out[0]["content"]  # 10-6=4
    # 后面 6 条保留
    for i in range(6):
        assert f"msg-{4 + i}" in out[1 + i]["content"]
    print(f"  10 -> 7 条 (1 summary + 6 kept), 压缩了 4 条")

    # 短消息不压缩
    short = [{"role": "user", "content": f"m{i}"} for i in range(3)]
    out2 = auto_compact(short, keep_last=6)
    assert len(out2) == 3
    print(f"  3 条短消息不压缩")
    print("✅ auto_compact 正常")
    print()


def test_backoff_delay():
    """测试指数退避"""
    print("=" * 60)
    print("测试: backoff_delay 指数退避 + 抖动")
    print("=" * 60)

    # cap=10 方便看
    for attempt in [0, 1, 2, 3, 5]:
        d = backoff_delay(attempt, base=1.0, cap=10.0)
        # 1*2^attempt + jitter[0,1) -> 应该有上限
        expected_max = min(1.0 * (2 ** attempt), 10.0) + 1.0
        expected_min = min(1.0 * (2 ** attempt), 10.0)
        assert expected_min <= d < expected_max
        print(f"  attempt={attempt}: delay={d:.2f}s (range [{expected_min:.1f}, {expected_max:.1f}))")

    # cap 限制
    d_high = backoff_delay(20, base=1.0, cap=10.0)
    assert d_high < 11.0  # cap + jitter
    print(f"  attempt=20 被 cap 限制: delay={d_high:.2f}s")
    print("✅ 退避策略正常")
    print()


def test_execute_recovery_paths():
    """测试 3 条路径都正确执行"""
    print("=" * 60)
    print("测试: execute_recovery 3 条路径")
    print("=" * 60)

    state = RecoveryState()
    msgs = [{"role": "user", "content": "x"}]

    # 1. continue 路径
    d = {"kind": "continue", "reason": "test"}
    new_msgs, retry = execute_recovery(d, state, msgs)
    assert retry is True
    assert new_msgs[-1]["content"] == CONTINUE_MESSAGE
    assert state.continuation_attempts == 1
    print(f"  continue: retry={retry}, msgs 加了 CONTINUE_MESSAGE")

    # 2. compact 路径
    d = {"kind": "compact", "reason": "test"}
    many_msgs = [{"role": "user", "content": f"m{i}"} for i in range(20)]
    new_msgs, retry = execute_recovery(d, state, many_msgs)
    assert retry is True
    assert "[Compacted Summary]" in new_msgs[0]["content"]
    assert state.compact_attempts == 1
    print(f"  compact: retry={retry}, msgs 压缩到 {len(new_msgs)} 条")

    # 3. backoff 路径 (sleep, 不改 msgs)
    d = {"kind": "backoff", "reason": "test"}
    start = time.time()
    new_msgs, retry = execute_recovery(d, state, msgs)
    elapsed = time.time() - start
    assert retry is True
    assert new_msgs is None  # backoff 不改 msgs
    assert state.transport_attempts == 1
    # 第一次 backoff: delay = 1 * 1 + jitter = 1-2s
    assert 0.5 < elapsed < 3.0
    print(f"  backoff: retry={retry}, msgs 不变, sleep {elapsed:.2f}s")

    # 4. fail 路径
    d = {"kind": "fail", "reason": "unknown"}
    new_msgs, retry = execute_recovery(d, state, msgs)
    assert retry is False
    assert new_msgs is None
    print(f"  fail: retry={retry}, 不动")
    print("✅ 3 条路径都正确")
    print()


def test_integration_with_agent():
    """测试整合: MiniAgent 使用 _call_model_with_recovery"""
    print("=" * 60)
    print("测试: MiniAgent 整合 recovery")
    print("=" * 60)

    import shutil
    test_dir = "test_s11_agent"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()

    from mini_agent.agent import MiniAgent

    agent = MiniAgent(workspace=test_dir, permission_mode="default",
                      permissions_path=f"{test_dir}/.perm.json")
    # 验证挂载
    assert agent.recovery_state is not None
    assert agent.recovery_state.continuation_attempts == 0
    print(f"  recovery_state: {agent.recovery_state.describe()}")

    # Mock client 让 create() 第一次抛 timeout, 第二次成功
    call_count = [0]

    def mock_create(**kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            raise ConnectionError("Connection timed out, please retry")
        # 第二次返回正常响应
        r = MagicMock()
        r.stop_reason = "end_turn"
        r.usage.input_tokens = 10
        r.usage.output_tokens = 5
        r.content = []
        r.content.append(MagicMock(type="text", text="OK"))
        return r

    agent.client.messages.create = mock_create

    # 调 _call_model_with_recovery 应: 1 次失败 -> backoff -> 2 次成功
    r = agent._call_model_with_recovery()
    assert r.stop_reason == "end_turn"
    assert call_count[0] == 2
    # 成功调用后 reset_transport() 会清零
    assert agent.recovery_state.transport_attempts == 0
    print(f"  mock: 第 1 次超时 -> backoff -> 第 2 次成功")
    print(f"  最终 call_count={call_count[0]}, transport={agent.recovery_state.transport_attempts} (成功重置)")

    # 再验证: max_tokens 触发 continue
    call_count2 = [0]
    def mock_create2(**kwargs):
        call_count2[0] += 1
        if call_count2[0] <= 1:
            r = MagicMock()
            r.stop_reason = "max_tokens"
            r.usage.input_tokens = 10
            r.usage.output_tokens = 5
            r.content = []
            return r
        # 第二次正常
        r = MagicMock()
        r.stop_reason = "end_turn"
        r.usage.input_tokens = 10
        r.usage.output_tokens = 5
        r.content = []
        r.content.append(MagicMock(type="text", text="done"))
        return r

    agent2 = MiniAgent(workspace=test_dir + "_2", permission_mode="default",
                       permissions_path=f"{test_dir}_2/.perm.json")
    Path(test_dir + "_2").mkdir(exist_ok=True)
    agent2.client.messages.create = mock_create2
    # reset 状态
    agent2.recovery_state = RecoveryState()

    r = agent2._call_model_with_recovery()
    assert r.stop_reason == "end_turn"
    assert agent2.recovery_state.continuation_attempts == 1
    # 验证 messages 末尾有 CONTINUE_MESSAGE (被截断那次注入)
    assert agent2.messages[-1]["content"] == CONTINUE_MESSAGE
    print(f"  mock: max_tokens -> continue -> 续写消息注入 -> 第 2 次成功")
    print(f"  最终 continuation={agent2.recovery_state.continuation_attempts}")

    shutil.rmtree(test_dir)
    shutil.rmtree(test_dir + "_2")
    print("✅ 整合正常")
    print()


if __name__ == "__main__":
    test_choose_recovery_continue()
    test_choose_recovery_compact()
    test_choose_recovery_backoff()
    test_choose_recovery_fail()
    test_recovery_state()
    test_apply_continue()
    test_auto_compact()
    test_backoff_delay()
    test_execute_recovery_paths()
    test_integration_with_agent()
    print("=" * 60)
    print("全部 s11 测试通过 ✅")
    print("=" * 60)
