"""
测试 s09: Memory System。
直接运行: cd my_agent && python3 test_s09_memory.py
"""
import sys
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_agent.memory import (
    MemoryStore, MEMORY_TYPES, safe_name, MEMORY_TOOLS
)


def test_safe_name():
    """测试文件名清理"""
    print("=" * 60)
    print("测试: safe_name (清理非法字符)")
    print("=" * 60)

    assert safe_name("prefer_tabs") == "prefer_tabs"
    assert safe_name("prefer tabs") == "prefer_tabs"
    assert safe_name("feedback/2024") == "feedback_2024"
    # 全非 ASCII 会被视为无效名, 抛 ValueError
    print("  prefer_tabs  ->", safe_name("prefer_tabs"))
    print("  prefer tabs   ->", safe_name("prefer tabs"))
    print("  feedback/2024 ->", safe_name("feedback/2024"))

    try:
        safe_name("")
        assert False
    except ValueError:
        print("  空字符串 -> ValueError (正确)")
    print("✅ safe_name 正常")
    print()


def test_save_and_load():
    """测试保存和加载"""
    print("=" * 60)
    print("测试: 保存 memory 到 .memory/")
    print("=" * 60)

    test_dir = "test_s09_dir"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()

    store = MemoryStore(memory_dir=f"{test_dir}/.memory")

    # 保存 4 类 memory
    store.save("prefer_tabs", "用户偏好用 tab 缩进", "user",
               "The user explicitly prefers tabs over spaces for indentation.")
    store.save("avoid_mock_heavy_tests", "避免大量 mock 的测试", "feedback",
               "User dislikes mock-heavy tests. Prefer real integration tests.")
    store.save("auth_compliance", "认证模块有合规要求", "project",
               "The auth module is subject to SOC2 compliance. Logging is mandatory.")
    store.save("incident_board", "事故看板地址", "reference",
               "Production incidents: https://example.com/board")

    # 验证文件存在
    mem_dir = Path(test_dir) / ".memory"
    assert (mem_dir / "prefer_tabs.md").exists()
    assert (mem_dir / "avoid_mock_heavy_tests.md").exists()
    assert (mem_dir / "incident_board.md").exists()
    print(f"  4 个 memory 文件已创建: {sorted(p.name for p in mem_dir.glob('*.md'))}")

    # 验证索引文件
    assert (mem_dir / "MEMORY.md").exists()
    index_text = (mem_dir / "MEMORY.md").read_text()
    assert "prefer_tabs" in index_text
    print("  MEMORY.md 索引已生成")

    # 验证加载
    assert len(store) == 4
    mem = store.get("prefer_tabs")
    assert mem["type"] == "user"
    assert "tabs" in mem["body"]
    print(f"  加载 prefer_tabs: type={mem['type']}")
    print("✅ 保存与加载正常")
    print()


def test_render_section():
    """测试渲染为 system prompt 段落"""
    print("=" * 60)
    print("测试: render_section 注入 system prompt")
    print("=" * 60)

    test_dir = "test_s09_render"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()

    store = MemoryStore(memory_dir=f"{test_dir}/.memory")
    store.save("pref_x", "测试", "user", "body x")
    store.save("ref_y", "测试", "reference", "body y")

    section = store.render_section()
    assert "# Long-term Memory" in section
    assert "pref_x" in section
    assert "[user]" in section
    assert "[reference]" in section
    print("  render_section 含标题 + 全部 memory")
    print(f"  长度: {len(section)} 字符")
    print("✅ 渲染正常")
    print()

    # 空 store 返回空
    shutil.rmtree(test_dir)
    Path(test_dir).mkdir()
    empty_store = MemoryStore(memory_dir=f"{test_dir}/.memory")
    assert empty_store.render_section() == ""
    print("  空 store 返回空字符串")
    shutil.rmtree(test_dir)
    print()


def test_types_validation():
    """测试类型校验"""
    print("=" * 60)
    print("测试: 类型校验")
    print("=" * 60)

    test_dir = "test_s09_types"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()
    store = MemoryStore(memory_dir=f"{test_dir}/.memory")

    # 合法类型
    for t in MEMORY_TYPES:
        store.save(f"m_{t}", f"测试 {t}", t, "body")
    print(f"  合法类型: {MEMORY_TYPES} 全部通过")

    # 非法类型
    try:
        store.save("bad", "测试", "invalid_type", "body")
        assert False
    except ValueError as e:
        print(f"  非法类型 'invalid_type' -> ValueError: {e}")

    shutil.rmtree(test_dir)
    print("✅ 类型校验正常")
    print()


def test_delete():
    """测试删除"""
    print("=" * 60)
    print("测试: 删除 memory")
    print("=" * 60)

    test_dir = "test_s09_del"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()
    store = MemoryStore(memory_dir=f"{test_dir}/.memory")
    store.save("to_delete", "测试", "user", "body")
    assert "to_delete" in store

    assert store.delete("to_delete") is True
    assert "to_delete" not in store
    assert not (Path(test_dir) / ".memory" / "to_delete.md").exists()
    print("  删除成功, 文件已移除")

    assert store.delete("to_delete") is False
    print("  重复删除返回 False")

    shutil.rmtree(test_dir)
    print("✅ 删除正常")
    print()


def test_persistence():
    """测试持久化 + 重新加载"""
    print("=" * 60)
    print("测试: 持久化 + 重新加载")
    print("=" * 60)

    test_dir = "test_s09_persist"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()

    # 第 1 次创建
    store1 = MemoryStore(memory_dir=f"{test_dir}/.memory")
    store1.save("p1", "持久化测试 1", "user", "body 1")
    store1.save("p2", "持久化测试 2", "feedback", "body 2")
    print(f"  写入 2 条: {len(store1)}")

    # 第 2 次重新加载
    store2 = MemoryStore(memory_dir=f"{test_dir}/.memory")
    assert len(store2) == 2
    assert store2.get("p1")["body"] == "body 1"
    assert store2.get("p2")["type"] == "feedback"
    print(f"  重新加载 2 条: 类型/正文都恢复")

    shutil.rmtree(test_dir)
    print("✅ 持久化正常")
    print()


def test_integration_with_agent():
    """测试整合: MiniAgent 自动挂载 MemoryStore + system 注入"""
    print("=" * 60)
    print("测试: MiniAgent 整合")
    print("=" * 60)

    test_dir = "test_s09_agent"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()

    # 预存 2 条 memory
    pre_store = MemoryStore(memory_dir=f"{test_dir}/.memory")
    pre_store.save("user_pref", "用户偏好简洁回答", "user",
                   "User prefers concise answers.")
    pre_store.save("project_compliance", "项目合规要求", "project",
                   "This project must follow SOC2 compliance.")

    from mini_agent.agent import MiniAgent
    agent = MiniAgent(workspace=test_dir, permission_mode="default",
                      permissions_path=f"{test_dir}/.perm.json")

    # 验证挂载
    assert agent.ctx.memory_store is not None
    assert len(agent.ctx.memory_store) == 2
    print(f"  MiniAgent 加载 {len(agent.ctx.memory_store)} 条预存 memory")

    # 验证 system prompt 包含 memory section
    assert "Long-term Memory" in agent.system
    assert "user_pref" in agent.system
    assert "project_compliance" in agent.system
    print(f"  system prompt 包含 memory section ({len(agent.system)} 字符)")

    # 测试 run_tool 路由
    from mini_agent.tools import run_tool
    env = run_tool("list_memories", {}, agent.ctx)
    assert "user_pref" in env["content"]
    print(f"  list_memories 工具正常")

    env = run_tool("save_memory", {
        "name": "new_pref", "description": "新偏好",
        "type": "user", "content": "New body"
    }, agent.ctx)
    assert "已保存" in env["content"]
    print(f"  save_memory 工具正常")

    env = run_tool("get_memory", {"name": "user_pref"}, agent.ctx)
    assert "concise" in env["content"]
    print(f"  get_memory 工具正常")

    # 验证文件落盘 (排除 MEMORY.md 索引)
    mem_files = [p for p in (Path(test_dir) / ".memory").glob("*.md")
                 if p.name != "MEMORY.md"]
    assert len(mem_files) == 3  # 2 预存 + 1 新增
    print(f"  .memory/ 目录共 {len(mem_files)} 条 memory (不含 MEMORY.md)")

    shutil.rmtree(test_dir)
    print("✅ 整合正常")
    print()


if __name__ == "__main__":
    test_safe_name()
    test_save_and_load()
    test_render_section()
    test_types_validation()
    test_delete()
    test_persistence()
    test_integration_with_agent()
    print("=" * 60)
    print("全部 s09 测试通过 ✅")
    print("=" * 60)
