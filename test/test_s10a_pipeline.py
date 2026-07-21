"""
测试 s10a: Message & Prompt Pipeline。
直接运行: cd my_agent && python3 test/test_s10a_pipeline.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_agent.pipeline import (
    normalize_messages, attach_memory_attachments, append_reminders,
    build_messages, build_api_payload,
    belongs_in_prompt, belongs_in_message, INTERNAL_KEYS,
)


def test_strip_internal_fields():
    """测试剥离内部字段"""
    print("=" * 60)
    print("测试: 剥离内部字段 (_internal / _source / _timestamp)")
    print("=" * 60)

    messages = [
        {
            "role": "user",
            "content": "hi",
            "_timestamp": 1234,
            "_source": "test",
        },
        {
            "role": "assistant",
            "content": [{"type": "text", "text": "hello", "_internal": "x"}],
        },
    ]
    cleaned = normalize_messages(messages)
    # 验证 _timestamp / _source / _internal 都没了
    for m in cleaned:
        for k in INTERNAL_KEYS:
            assert k not in m, f"内部字段 {k} 没被剥离"
        if isinstance(m.get("content"), list):
            for block in m["content"]:
                if isinstance(block, dict):
                    for k in INTERNAL_KEYS:
                        assert k not in block, f"内部字段 {k} 没从 block 剥离"
    print(f"  剥离 {len(INTERNAL_KEYS)} 个内部字段: {sorted(INTERNAL_KEYS)}")
    print("✅ 内部字段剥离正常")
    print()


def test_tool_use_paired():
    """测试 tool_use 配对补齐"""
    print("=" * 60)
    print("测试: tool_use 必须配对 tool_result")
    print("=" * 60)

    # 缺失 tool_result 的 tool_use
    messages = [
        {"role": "user", "content": "run pytest"},
        {
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": "t1", "name": "run_shell", "input": {"cmd": "pytest"}},
            ],
        },
    ]
    fixed = normalize_messages(messages)
    # 应该补齐 (cancelled) tool_result
    assert len(fixed) == 3
    last = fixed[-1]
    assert last["role"] == "user"
    assert last["content"][0]["type"] == "tool_result"
    assert last["content"][0]["tool_use_id"] == "t1"
    assert "cancelled" in last["content"][0]["content"]
    print(f"  补齐 (cancelled): tool_use_id=t1")

    # 已有配对的不应重复补
    messages2 = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": "t1", "name": "x", "input": {}}
        ]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}
        ]},
    ]
    fixed2 = normalize_messages(messages2)
    # t1 已有 result, 不应再补
    result_count = sum(
        1 for m in fixed2
        if isinstance(m.get("content"), list)
        for b in m["content"]
        if isinstance(b, dict) and b.get("type") == "tool_result"
        and b.get("tool_use_id") == "t1"
    )
    assert result_count == 1
    print(f"  已有配对不重复补: total_result_for_t1={result_count}")
    print("✅ tool_use 配对补齐正常")
    print()


def test_merge_consecutive_same_role():
    """测试合并连续同角色消息"""
    print("=" * 60)
    print("测试: 合并连续同角色 (满足 '严格交替' 约束)")
    print("=" * 60)

    messages = [
        {"role": "user", "content": "第一句"},
        {"role": "user", "content": "第二句"},
        {"role": "assistant", "content": "回 1"},
        {"role": "user", "content": "第三句"},
        {"role": "user", "content": "第四句"},
    ]
    merged = normalize_messages(messages)
    # 应该有 3 条: user(1+2) / assistant(1) / user(3+4)
    assert len(merged) == 3
    assert merged[0]["role"] == "user"
    assert "第一句" in merged[0]["content"][0]["text"]
    assert "第二句" in merged[0]["content"][1]["text"]
    assert merged[1]["role"] == "assistant"
    assert merged[2]["role"] == "user"
    assert "第三句" in merged[2]["content"][0]["text"]
    print(f"  5 -> 3 条, 连续 user 已合并")
    print("✅ 连续同角色合并正常")
    print()


def test_attach_memory_attachments():
    """测试 attachment 注入"""
    print("=" * 60)
    print("测试: memory attachments 注入到 messages 尾部")
    print("=" * 60)

    messages = [
        {"role": "user", "content": "写代码"},
        {"role": "assistant", "content": "好的"},
    ]
    attachments = [
        {"name": "code-review-skill", "body": "code review 清单..."},
        {"name": "user-pref", "body": "用 tabs 缩进"},
    ]
    out = attach_memory_attachments(messages, attachments)

    # 应追加 1 条 user 消息, 含 2 个 attachment
    assert len(out) == 3
    last = out[-1]
    assert last["role"] == "user"
    assert "Memory Attachments" in last["content"]
    assert "code-review-skill" in last["content"]
    assert "user-pref" in last["content"]
    print(f"  2 个 attachment 拼到 1 条 user 消息")

    # 空 attachments 不追加
    out2 = attach_memory_attachments(messages, [])
    assert len(out2) == 2
    print("  空 attachments 不追加")
    print("✅ attachment 注入正常")
    print()


def test_append_reminders():
    """测试 reminder 追加"""
    print("=" * 60)
    print("测试: reminders 追加到 messages 尾部")
    print("=" * 60)

    messages = [{"role": "user", "content": "hi"}]
    out = append_reminders(messages, [
        "todo 3 轮没更新",
        "后台任务 pytest 完成",
    ])
    assert len(out) == 2
    last = out[-1]
    assert last["role"] == "user"
    assert "Reminders" in last["content"]
    assert "todo 3 轮没更新" in last["content"]
    assert "后台任务 pytest 完成" in last["content"]
    print(f"  2 个 reminder 拼到 1 条 user 消息")

    # 空 reminders 不追加
    out2 = append_reminders(messages, [])
    assert len(out2) == 1
    print("  空 reminders 不追加")
    print("✅ reminder 追加正常")
    print()


def test_build_messages_full_pipeline():
    """测试完整 build_messages: normalize -> attachment -> reminder"""
    print("=" * 60)
    print("测试: build_messages 完整管道")
    print("=" * 60)

    raw = [
        {"role": "user", "content": "问题 1"},
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": "t1", "name": "x", "input": {}}
        ]},
        {"role": "user", "content": "问题 2"},
    ]
    out = build_messages(
        raw,
        attachments=[{"name": "ctx", "body": "上下文补充"}],
        reminders=["测试 reminder"],
    )
    print(f"  {len(raw)} -> {len(out)} 条 messages")
    assert len(out) >= 4
    # 末尾应该是 reminder
    assert "Reminders" in out[-1]["content"]
    # 倒数第 2 条应该是 attachment
    assert "Memory Attachments" in out[-2]["content"]
    print("✅ 完整管道正常")
    print()


def test_build_api_payload():
    """测试 build_api_payload"""
    print("=" * 60)
    print("测试: build_api_payload 3 个并列输入面")
    print("=" * 60)

    payload = build_api_payload(
        system_prompt="[6 段 prompt]",
        raw_messages=[{"role": "user", "content": "hi"}],
        tools=[{"name": "read_file", "description": "read"}],
        reminders=["r1"],
        model="deepseek-v4-flash",
    )
    # 3 个并列输入面
    assert "system" in payload
    assert "messages" in payload
    assert "tools" in payload
    assert payload["model"] == "deepseek-v4-flash"
    assert payload["system"] == "[6 段 prompt]"
    # messages 经过 pipeline, 末尾有 reminder
    assert "r1" in payload["messages"][-1]["content"]
    print(f"  3 个并列面: system / messages / tools")
    print(f"  messages 末尾: {payload['messages'][-1]['content'][:50]}...")
    print("✅ build_api_payload 正常")
    print()


def test_3_layer_boundaries():
    """测试 3 层边界判断"""
    print("=" * 60)
    print("测试: belongs_in_prompt / belongs_in_message 边界判断")
    print("=" * 60)

    # prompt block: 长期稳定
    assert belongs_in_prompt("core") is True
    assert belongs_in_prompt("tools_list") is True
    assert belongs_in_prompt("memory_manifest") is True
    assert belongs_in_prompt("claude_md") is True
    print("  prompt block 边界: core / tools_list / memory_manifest / claude_md")

    # message: 当前轮上下文
    assert belongs_in_message("tool_result") is True
    assert belongs_in_message("reminder") is True
    assert belongs_in_message("hook_inject") is True
    print("  message 边界: tool_result / reminder / hook_inject")

    # 交叉
    assert belongs_in_prompt("tool_result") is False
    assert belongs_in_message("core") is False
    print("  交叉判断: 各自不重叠")
    print("✅ 3 层边界正确")
    print()


def test_integration_with_agent():
    """测试整合: MiniAgent 使用 build_api_payload 构造请求"""
    print("=" * 60)
    print("测试: MiniAgent 整合 build_api_payload")
    print("=" * 60)

    import shutil
    test_dir = "test_s10a_agent"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()

    from mini_agent.agent import MiniAgent
    from mini_agent.pipeline import build_api_payload

    agent = MiniAgent(workspace=test_dir, permission_mode="default",
                      permissions_path=f"{test_dir}/.perm.json")

    # 模拟构造 payload (不调真实 LLM)
    payload = build_api_payload(
        system_prompt=agent.system,
        raw_messages=[
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": [
                {"type": "tool_use", "id": "t1", "name": "calculator", "input": {"expr": "1+1"}}
            ]},
        ],
        tools=agent.tools,
        reminders=agent._collect_reminders(),
        model="deepseek-v4-flash",
    )

    # 验证 3 个输入面
    assert "可用工具" in payload["system"]  # 6 段 prompt
    assert payload["tools"][0]["name"] == "calculator"
    assert len(payload["messages"]) == 3  # 原始 2 + 补齐 1
    # 末尾补齐的 (cancelled) tool_result
    assert "cancelled" in payload["messages"][-1]["content"][0]["content"]
    print("  payload 含 3 个并列面")
    print(f"  messages 数: {len(payload['messages'])} (原始 2 + 补齐 1)")
    print("✅ 整合正常")

    shutil.rmtree(test_dir)
    print()


if __name__ == "__main__":
    test_strip_internal_fields()
    test_tool_use_paired()
    test_merge_consecutive_same_role()
    test_attach_memory_attachments()
    test_append_reminders()
    test_build_messages_full_pipeline()
    test_build_api_payload()
    test_3_layer_boundaries()
    test_integration_with_agent()
    print("=" * 60)
    print("全部 s10a 测试通过 ✅")
    print("=" * 60)
