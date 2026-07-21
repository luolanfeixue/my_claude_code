"""
测试 s10: System Prompt Builder (6 段组装)。
直接运行: cd my_agent && python3 test/test_s10_prompt.py
"""
import sys
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_agent.prompt import (
    SystemPromptBuilder, load_claude_md_chain, DYNAMIC_BOUNDARY
)


def test_section_order():
    """测试 6 段按顺序拼接"""
    print("=" * 60)
    print("测试: 6 段按顺序拼接")
    print("=" * 60)

    b = SystemPromptBuilder(
        core="我是助手",
        tools=[{"name": "read_file", "description": "读文件"}],
        skills=[{"name": "code-review", "description": "代码审查"}],
        memory_section="user 偏好简洁",
        claude_md_chain=[{"scope": "project_root", "path": "/x/CLAUDE.md",
                          "content": "项目规则: 不要 mock"}],
        cwd="/workspace",
        model="deepseek-v4-flash",
        date="2026-07-21",
        mode="auto",
    )
    result = b.build()

    # 6 段都应出现
    assert "我是助手" in result
    assert "read_file" in result
    assert "code-review" in result
    assert "user 偏好简洁" in result
    assert "项目规则: 不要 mock" in result
    assert "/workspace" in result
    assert "deepseek-v4-flash" in result
    print("  6 段全部出现: core / tools / skills / memory / claude_md / dynamic")

    # 顺序检查: core 必须在 tools 前, tools 必须在 skills 前, ...
    pos_core = result.find("我是助手")
    pos_tools = result.find("read_file")
    pos_skills = result.find("code-review")
    pos_memory = result.find("user 偏好简洁")
    pos_claude = result.find("项目规则")
    pos_dynamic = result.find("当前环境")
    assert pos_core < pos_tools < pos_skills < pos_memory < pos_claude < pos_dynamic
    print("  顺序正确: core -> tools -> skills -> memory -> claude_md -> dynamic")
    print("✅ 6 段顺序正确")
    print()


def test_dynamic_boundary():
    """测试 DYNAMIC_BOUNDARY 分隔稳定/动态"""
    print("=" * 60)
    print("测试: DYNAMIC_BOUNDARY 分隔")
    print("=" * 60)

    b = SystemPromptBuilder(
        core="稳定说明",
        tools=[{"name": "t1", "description": "工具1"}],
        cwd="/w", model="m", date="d", mode="auto",
    )
    result = b.build()

    assert DYNAMIC_BOUNDARY in result
    boundary_pos = result.find(DYNAMIC_BOUNDARY)
    core_pos = result.find("稳定说明")
    dynamic_pos = result.find("# 当前环境")

    # 稳定段在 boundary 前, 动态段在 boundary 后
    assert core_pos < boundary_pos
    assert dynamic_pos > boundary_pos
    print(f"  边界位置: {boundary_pos}")
    print(f"  core 在边界前, dynamic 在边界后 ✓")
    print("✅ DYNAMIC_BOUNDARY 分隔正确")
    print()


def test_empty_sections():
    """测试空段被自动跳过"""
    print("=" * 60)
    print("测试: 空段自动跳过")
    print("=" * 60)

    # 只设 core 和 dynamic
    b = SystemPromptBuilder(
        core="只有核心",
        cwd="/w", model="m", date="d", mode="auto",
    )
    result = b.build()

    # tools / skills / memory / claude_md 段标题不应出现
    assert "可用工具" not in result
    assert "可用 Skills" not in result
    assert "Long-term Memory" not in result
    assert "CLAUDE.md 指令链" not in result
    # 核心和动态应出现
    assert "只有核心" in result
    assert "当前环境" in result
    print("  空段 (tools/skills/memory/claude_md) 自动跳过")
    print("✅ 空段处理正确")
    print()


def test_all_empty():
    """测试全部空时仍返回有效内容"""
    print("=" * 60)
    print("测试: 全部空时 fallback")
    print("=" * 60)

    b = SystemPromptBuilder(cwd="/w", model="m", date="d", mode="auto")
    result = b.build()
    # 至少 dynamic 段会出现
    assert "当前环境" in result
    print("  只剩 dynamic 段, 仍返回有效内容")
    print("✅ 全部空 fallback 正确")
    print()


def test_claude_md_loading():
    """测试 CLAUDE.md 多级加载"""
    print("=" * 60)
    print("测试: CLAUDE.md 多级加载")
    print("=" * 60)

    test_dir = "test_s10_claude"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()

    # 创建 3 级 CLAUDE.md
    (Path(test_dir) / "CLAUDE.md").write_text("# 项目根规则\n用 TDD", encoding="utf-8")
    sub = Path(test_dir) / "src"
    sub.mkdir()
    (sub / "CLAUDE.md").write_text("# 子目录规则\n这个目录用 snake_case", encoding="utf-8")

    chain = load_claude_md_chain(
        cwd=str(Path(test_dir).resolve()),
        user_global=False,  # 不读 ~/.claude/CLAUDE.md
        extra_paths=["src"],
    )
    assert len(chain) == 2
    assert chain[0]["scope"] == "project_root"
    assert "TDD" in chain[0]["content"]
    assert chain[1]["scope"] == "subdir:src"
    assert "snake_case" in chain[1]["content"]
    print(f"  加载了 {len(chain)} 级 CLAUDE.md")
    print(f"  scope 顺序: {[c['scope'] for c in chain]}")

    # 不存在的子目录不报错
    chain2 = load_claude_md_chain(
        cwd=str(Path(test_dir).resolve()),
        user_global=False,
        extra_paths=["nonexistent"],
    )
    assert len(chain2) == 1
    print(f"  不存在的子目录被跳过: {len(chain2)} 级")

    shutil.rmtree(test_dir)
    print("✅ CLAUDE.md 多级加载正常")
    print()


def test_integration_with_agent():
    """测试整合: MiniAgent 使用 builder 生成 system prompt"""
    print("=" * 60)
    print("测试: MiniAgent 整合 SystemPromptBuilder")
    print("=" * 60)

    test_dir = "test_s10_agent"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()

    # 预存 1 个 memory
    from mini_agent.memory import MemoryStore
    pre_store = MemoryStore(memory_dir=f"{test_dir}/.memory")
    pre_store.save("p1", "用户偏好", "user", "prefers concise answers")

    # 预存 1 个 CLAUDE.md
    (Path(test_dir) / "CLAUDE.md").write_text(
        "项目规则: 优先用 TDD", encoding="utf-8"
    )

    # 预存 1 个 skill (项目自带)
    skills_dir = Path(test_dir) / "skills" / "demo"
    skills_dir.mkdir(parents=True)
    (skills_dir / "SKILL.md").write_text(
        "---\nname: demo\ndescription: A demo skill\n---\n# Demo body\n",
        encoding="utf-8",
    )

    from mini_agent.agent import MiniAgent
    agent = MiniAgent(workspace=test_dir, permission_mode="auto",
                      permissions_path=f"{test_dir}/.perm.json",
                      skills_dir=str(Path(test_dir) / "skills"))

    # 验证 system prompt 是 6 段组装
    system = agent.system

    # 6 段都应出现
    assert "你是一个有用的助理" in system
    assert "可用工具" in system
    assert "可用 Skills" in system
    assert "Long-term Memory" in system
    assert "CLAUDE.md 指令链" in system
    assert "当前环境" in system
    print("  6 段全部出现 ✓")

    # 顺序: core -> tools -> skills -> memory -> claude_md -> dynamic
    pos = [system.find(s) for s in [
        "你是一个有用的助理", "可用工具", "可用 Skills",
        "Long-term Memory", "CLAUDE.md 指令链", "当前环境"
    ]]
    assert pos == sorted(pos), f"顺序错: {pos}"
    print(f"  6 段顺序正确: {pos}")

    # DYNAMIC_BOUNDARY
    assert DYNAMIC_BOUNDARY in system
    print(f"  DYNAMIC_BOUNDARY 分隔存在 ✓")

    # 内容验证
    # render_section 只列 manifest (name + description), 正文通过 get_memory 加载
    assert "用户偏好" in system  # memory manifest description
    assert "优先用 TDD" in system  # CLAUDE.md 正文
    assert "auto" in system  # mode
    assert test_dir in system  # cwd
    print(f"  memory / claude_md / mode / cwd 都正确注入")

    shutil.rmtree(test_dir)
    print("✅ MiniAgent 整合 builder 正常")
    print()


if __name__ == "__main__":
    test_section_order()
    test_dynamic_boundary()
    test_empty_sections()
    test_all_empty()
    test_claude_md_loading()
    test_integration_with_agent()
    print("=" * 60)
    print("全部 s10 测试通过 ✅")
    print("=" * 60)
