"""
测试 11·05 上下文工程四能力: 每成分预算 / 相关性过滤 / lost-in-middle 重排 / 工具剪枝。
直接运行: cd mini_cluade_code && python3 test/test_context_engine.py
"""
import sys
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.context_engine import (
    count_tokens, ContextBudget, score_relevance, filter_relevant,
    reorder_lost_in_middle, classify_intent, prune_tools, ContextEngine,
    TOOL_CATEGORIES,
)
from src.tools import TOOLS


def test_count_tokens_mixed():
    print("=" * 60)
    print("测试: 中英混合 token 估算")
    print("=" * 60)
    assert count_tokens("") == 0
    assert count_tokens("读取文件内容") > 0          # 中文按字
    assert count_tokens("read file content") > 0     # 英文按词
    assert count_tokens("读取 file 内容") > 0
    print(f"  '读取文件内容' -> {count_tokens('读取文件内容')} tokens")
    print("✅ 中英混合估算正常\n")


def test_budget_allocate_cap_reserve():
    print("=" * 60)
    print("测试: 每成分预算分配 (成分上限 + 生成预留 + 全局剩余)")
    print("=" * 60)
    b = ContextBudget(max_tokens=10000, generation_reserve=2000)
    assert b.available == 8000
    _, t1 = b.allocate("system_prompt", "你是助理。" * 50, max_tokens=500)
    assert t1 <= 500                       # 成分上限截断
    _, t2 = b.allocate("tools", "工具定义 " * 5000, max_tokens=3000)
    assert t2 <= 3000
    # 全局剩余约束: 已用接近 available 时再分配会被截到剩余以内
    b.allocate("history", "历史 " * 50000, max_tokens=8000)
    assert sum(b.allocations.values()) <= b.available
    assert b.remaining() >= 0
    print(b.report())
    print("✅ 预算分配/截断/预留正常\n")


def test_budget_waste_flags():
    print("=" * 60)
    print("测试: 浪费检测 (>30% 成分)")
    print("=" * 60)
    b = ContextBudget(max_tokens=10000, generation_reserve=1000)
    b.allocate("tools", "x " * 5000)       # 占大头
    flags = b.waste_flags(threshold=0.30)
    assert any(c == "tools" for c, _, _ in flags)
    print(f"  浪费成分: {[(c, s) for c, _, s in flags]}")
    print("✅ 浪费检测正常\n")


def test_relevance_filter():
    print("=" * 60)
    print("测试: 相关性过滤")
    print("=" * 60)
    docs = [
        "JWT authentication token expiry bug fix",
        "PostgreSQL connection pooling settings",
        "CSS styling guide for frontend buttons",
    ]
    kept, scores = filter_relevant(docs, "fix the JWT authentication token bug", threshold=0.1)
    assert any("JWT" in d for d in kept)
    assert not any("CSS" in d for d in kept)
    print(f"  保留 {len(kept)}/{len(docs)} 篇, 分数 {scores}")
    print("✅ 相关性过滤正常\n")


def test_reorder_lost_in_middle():
    print("=" * 60)
    print("测试: lost-in-the-middle 重排 (高分两端, 低分中间)")
    print("=" * 60)
    items = ["A", "B", "C", "D", "E"]
    scores = [0.95, 0.60, 0.05, 0.80, 0.30]
    out = reorder_lost_in_middle(items, scores)
    # 最高分 A 在最前, 次高 D 在最后附近; 最低分 C 在中间
    assert out[0] == "A"
    assert out[-1] in ("B", "D")
    assert "C" in out[1:-1]
    print(f"  重排: {out}")
    print("✅ 重排正常\n")


def test_classify_intent_chinese():
    print("=" * 60)
    print("测试: 中文意图分类")
    print("=" * 60)
    assert "files" in classify_intent("读取这个文件的内容")
    assert "memory" in classify_intent("记住用户的偏好")
    assert "planning" in classify_intent("创建一个任务并规划进度")
    assert classify_intent("今天天气怎么样") == []   # 无命中
    print("✅ 中文意图分类正常\n")


def test_prune_tools_real_registry():
    print("=" * 60)
    print("测试: 在真实 33 工具注册表上剪枝")
    print("=" * 60)
    assert len(TOOLS) == 33
    # 文件类查询 -> 只留文件相关, 砍掉记忆/团队等
    pruned = prune_tools(TOOLS, "读取文件内容并写入结果", token_budget=5000)
    names = {t["name"] for t in pruned}
    assert "read_file" in names and "write_file" in names
    assert "save_memory" not in names and "spawn_teammate" not in names
    assert len(pruned) < len(TOOLS)
    # 无意图命中 -> 不剪枝, 返回全部 (安全兜底)
    assert len(prune_tools(TOOLS, "今天天气怎么样")) == 33
    print(f"  文件查询: 33 -> {len(pruned)} 工具 {sorted(names)}")
    print("✅ 真实注册表剪枝正常\n")


def test_prune_keeps_history_tools():
    print("=" * 60)
    print("测试: 剪枝强制保留历史已调用工具")
    print("=" * 60)
    # 文件查询, 但历史调用过 save_memory -> 必须保留它, 保证 tool_use 历史合法
    pruned = prune_tools(TOOLS, "读取文件", keep_names={"save_memory"}, token_budget=5000)
    names = {t["name"] for t in pruned}
    assert "save_memory" in names
    assert "read_file" in names
    print(f"  保留历史工具 save_memory + 意图工具 read_file: {sorted(names)}")
    print("✅ 历史安全保留正常\n")


def test_engine_assemble_and_attachments():
    print("=" * 60)
    print("测试: ContextEngine 组装 + 附件过滤重排")
    print("=" * 60)
    eng = ContextEngine(max_tokens=128000, generation_reserve=4000, tool_budget=3000)
    atts = [
        {"name": "jwt", "body": "JWT authentication token expiry fix"},
        {"name": "css", "body": "CSS styling guide for buttons"},
        {"name": "auth", "body": "authentication flow and token refresh"},
    ]
    res = eng.assemble("读取文件并修复 JWT authentication token bug", TOOLS,
                       system_prompt="你是助理。", history_text="", attachments=atts)
    assert res["tools_after"] < res["tools_before"]
    # CSS 附件被过滤掉, JWT/auth 保留
    att_names = {a["name"] for a in res["attachments"]}
    assert "css" not in att_names
    assert "jwt" in att_names
    assert "budget" in res and "report" in res
    print(f"  工具 33 -> {res['tools_after']}; 附件保留 {sorted(att_names)}")
    print(res["report"])
    print("✅ 引擎组装 + 附件过滤重排正常\n")


def test_agent_integration():
    print("=" * 60)
    print("测试: MiniAgent live payload 剪枝 (不调真实 LLM)")
    print("=" * 60)
    test_dir = "test_ctx_engine_agent"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()
    from src.agent import MiniAgent
    agent = MiniAgent(workspace=test_dir, permission_mode="default",
                      permissions_path=f"{test_dir}/.perm.json")
    assert len(agent.tools) == 33                 # self.tools 保持全量
    agent.messages.append({"role": "user", "content": "读取这个文件的内容"})
    pruned = agent._payload_tools()
    assert len(pruned) < 33                        # live payload 被剪枝
    assert any(t["name"] == "read_file" for t in pruned)
    # 历史调用过的工具强制保留
    agent.messages.append({"role": "assistant", "content": [
        {"type": "tool_use", "id": "t1", "name": "save_memory", "input": {}}]})
    pruned2 = agent._payload_tools()
    assert any(t["name"] == "save_memory" for t in pruned2)
    print(f"  self.tools=33 (全量); live payload 剪枝 -> {len(pruned)}; 历史工具保留 OK")
    shutil.rmtree(test_dir)
    print("✅ MiniAgent 集成正常\n")


if __name__ == "__main__":
    test_count_tokens_mixed()
    test_budget_allocate_cap_reserve()
    test_budget_waste_flags()
    test_relevance_filter()
    test_reorder_lost_in_middle()
    test_classify_intent_chinese()
    test_prune_tools_real_registry()
    test_prune_keeps_history_tools()
    test_engine_assemble_and_attachments()
    test_agent_integration()
    print("=" * 60)
    print("全部 11·05 上下文工程测试通过 ✅")
    print("=" * 60)
