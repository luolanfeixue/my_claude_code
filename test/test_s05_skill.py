"""
测试 s05: Skills 按需知识加载。
直接运行: cd my_agent && python test_s05_skill.py
"""
import sys
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_agent.skill import (
    SkillRegistry, parse_frontmatter, build_system_with_skills
)


def test_frontmatter():
    """测试 frontmatter 解析"""
    print("=" * 60)
    print("测试: frontmatter 解析")
    print("=" * 60)

    sample = """---
name: test-skill
description: A test skill
author: alice
---

# This is the body
Multi-line body text.
"""
    meta, body = parse_frontmatter(sample)
    assert meta["name"] == "test-skill"
    assert meta["description"] == "A test skill"
    assert meta["author"] == "alice"
    assert "# This is the body" in body
    assert "Multi-line body" in body
    print(f"  meta: {meta}")
    print(f"  body 长度: {len(body)} 字符")
    print("✅ frontmatter 解析正确")

    # 无 frontmatter
    no_meta = "Just a plain text without frontmatter"
    meta2, body2 = parse_frontmatter(no_meta)
    assert meta2 == {}
    assert body2 == no_meta
    print("✅ 无 frontmatter 时退化为全文 body")
    print()


def test_registry():
    """测试 SkillRegistry"""
    print("=" * 60)
    print("测试: SkillRegistry (加载 + 发现)")
    print("=" * 60)

    # 使用项目自带的 skills/ 目录 (用绝对路径, 不依赖 cwd)
    skills_dir = Path(__file__).parent.parent / "skills"
    registry = SkillRegistry(skills_dir=str(skills_dir))
    assert len(registry) >= 3
    print(f"  发现 {len(registry)} 个 skill: {list(registry.skills.keys())}")

    # 验证 manifest
    manifests = registry.list_manifests()
    assert len(manifests) >= 3
    for m in manifests:
        assert "name" in m
        assert "description" in m
        assert len(m["description"]) > 0
    print(f"✅ 全部 manifest 含 name + description")

    # 验证 describe_available 渲染
    desc = registry.describe_available()
    assert "code-review" in desc
    assert "git-workflow" in desc
    assert "mcp-builder" in desc
    print(f"✅ describe_available 渲染正确")

    # 验证按需加载
    full = registry.load_full_text("code-review")
    assert '<skill name="code-review">' in full
    assert "Code Review Checklist" in full
    assert "LGTM" in full  # body 内容
    print(f"✅ load_skill 返回完整正文 ({len(full)} 字符)")

    # 验证错误处理
    err = registry.load_full_text("nonexistent")
    assert "<error>" in err
    print("✅ 不存在的 skill 返回错误信息")

    # __contains__ 协议
    assert "code-review" in registry
    assert "nonexistent" not in registry
    print("✅ __contains__ 协议正常")
    print()


def test_two_layer_loading():
    """测试两层加载: 轻量目录 vs 按需正文"""
    print("=" * 60)
    print("测试: 两层加载 (轻量目录 + 按需正文)")
    print("=" * 60)

    registry = SkillRegistry(skills_dir=str(Path(__file__).parent.parent / "skills"))
    base = "你是一个助手。"
    full_system = build_system_with_skills(base, registry)

    # 验证 system 包含目录 (轻量)
    assert "可用 Skills" in full_system
    assert "code-review" in full_system
    assert "git-workflow" in full_system
    # 但不应该包含 body 内容
    assert "LGTM" not in full_system  # body 不进 system
    assert "Branch naming" not in full_system  # body 不进 system
    print(f"✅ system 包含轻量目录 ({len(full_system)} 字符)")
    print(f"   但不含完整正文")

    # 验证按需加载返回完整正文
    body = registry.load_full_text("git-workflow")
    assert "Branch naming" in body
    assert "feat/" in body
    assert '<skill name="git-workflow">' in body
    print(f"✅ load_skill 后正文才注入 ({len(body)} 字符)")

    # 验证 system 仍然没被修改 (按需层不影响稳定层)
    full_system_2 = build_system_with_skills(base, registry)
    assert full_system == full_system_2
    print("✅ 稳定层 (system) 不被按需层污染")
    print()


def test_skill_via_run_tool():
    """测试通过 run_tool 调用 load_skill 和 list_skills"""
    print("=" * 60)
    print("测试: run_tool 路由 (load_skill + list_skills)")
    print("=" * 60)

    from mini_agent.agent import MiniAgent

    # 用临时 skills 目录
    test_dir = "test_s05_dir"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()
    skills_dir = Path(test_dir) / "skills"
    skills_dir.mkdir()
    (skills_dir / "demo").mkdir()
    (skills_dir / "demo" / "SKILL.md").write_text(
        "---\nname: demo\ndescription: A demo skill for tests\n---\n"
        "# Demo Skill\n\nThis is the body.\n",
        encoding="utf-8"
    )

    agent = MiniAgent(cwd=test_dir, skills_dir=str(skills_dir))
    assert agent.ctx.skill_registry is not None
    assert len(agent.ctx.skill_registry) == 1
    print(f"  agent 自动挂载 SkillRegistry: {len(agent.ctx.skill_registry)} 个 skill")

    # 测试 list_skills
    from mini_agent.tools import run_tool
    env = run_tool("list_skills", {}, agent.ctx)
    assert "demo" in env["content"]
    assert "demo skill" in env["content"]
    print(f"✅ list_skills 工具返回目录: {env['content'][:50]}")

    # 测试 load_skill
    env = run_tool("load_skill", {"name": "demo"}, agent.ctx)
    assert '<skill name="demo">' in env["content"]
    assert "Demo Skill" in env["content"]
    assert "This is the body" in env["content"]
    print(f"✅ load_skill 工具返回正文 ({len(env['content'])} 字符)")

    # 测试加载不存在的 skill
    env = run_tool("load_skill", {"name": "nonexistent"}, agent.ctx)
    assert env["is_error"] is True
    assert "<error>" in env["content"]
    print("✅ load_skill 错误处理正常")

    # 验证 system prompt 自动包含 skill 目录
    assert "可用 Skills" in agent.system
    assert "demo" in agent.system
    print(f"✅ agent.system 自动包含 skill 目录 ({len(agent.system)} 字符)")

    # 清理
    shutil.rmtree(test_dir)
    print()


def test_no_skills_dir():
    """测试 skills 目录不存在时不报错"""
    print("=" * 60)
    print("测试: skills 目录不存在的边界")
    print("=" * 60)

    registry = SkillRegistry(skills_dir="nonexistent_path")
    assert len(registry) == 0
    print(f"✅ 空目录安全: {len(registry)} 个 skill")

    desc = registry.describe_available()
    assert "无可用" in desc
    print(f"✅ describe_available 降级正常")

    base = "你是一个助手。"
    full = build_system_with_skills(base, registry)
    assert full == base  # 不追加任何内容
    print(f"✅ 空 skill 目录时 system 不被追加")
    print()


if __name__ == "__main__":
    test_frontmatter()
    test_registry()
    test_two_layer_loading()
    test_skill_via_run_tool()
    test_no_skills_dir()
    print("=" * 60)
    print("全部 s05 测试通过 ✅")
    print("=" * 60)
