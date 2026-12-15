"""
测试 14·07: memory.py 新增 search(query, top_k) + 引用字段 session_id/turn_id。
直接运行: cd mini_cluade_code && python3 test/test_s09_memory_search.py
"""
import sys
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.memory import MemoryStore


def _store(name):
    d = Path(name)
    if d.exists():
        shutil.rmtree(d)
    d.mkdir()
    return MemoryStore(memory_dir=f"{name}/.memory"), d


def test_search_relevance():
    print("=" * 60)
    print("测试: 相关性搜索 (高分优先, 无关项不返回)")
    print("=" * 60)
    store, d = _store("test_mem_search_rel")
    store.save("jwt", "JWT 认证 token 过期修复", "project",
               "JWT authentication token expiry bug fix")
    store.save("pg", "PostgreSQL 连接池", "project",
               "PostgreSQL connection pooling settings")
    store.save("css", "CSS 样式指南", "reference",
               "CSS styling guide for frontend buttons")
    hits = store.search("JWT authentication token bug", top_k=3)
    assert hits and hits[0]["name"] == "jwt"
    assert all(h["name"] != "css" for h in hits)   # 无关项 score=0 被过滤
    assert hits[0]["score"] > 0
    print(f"  命中: {[(h['name'], h['score']) for h in hits]}")
    shutil.rmtree(d)
    print("✅ 相关性搜索正常\n")


def test_search_chinese_and_topk():
    print("=" * 60)
    print("测试: 中文搜索 + top_k 限制")
    print("=" * 60)
    store, d = _store("test_mem_search_cn")
    store.save("m1", "用户偏好简洁回答", "user", "用户喜欢简洁的回答风格")
    store.save("m2", "项目合规要求", "project", "项目必须遵循 SOC2 合规")
    store.save("m3", "事故看板", "reference", "生产事故看板地址")
    hits = store.search("用户偏好", top_k=1)
    assert len(hits) == 1 and hits[0]["name"] == "m1"
    print(f"  中文 query '用户偏好' top_k=1 -> {hits[0]['name']}")
    shutil.rmtree(d)
    print("✅ 中文搜索 + top_k 正常\n")


def test_citation_fields():
    print("=" * 60)
    print("测试: 引用字段 session_id/turn_id (写入/读取/落盘/重载)")
    print("=" * 60)
    store, d = _store("test_mem_cite")
    store.save("fact", "一条事实", "project", "body", session_id="call-123", turn_id=7)
    got = store.get("fact")
    assert got["session_id"] == "call-123" and got["turn_id"] == 7
    # 落盘 frontmatter 含引用字段
    text = (d / ".memory" / "fact.md").read_text()
    assert "session_id: call-123" in text and "turn_id: 7" in text
    # 重载后保留, turn_id 归一为 int
    store2 = MemoryStore(memory_dir=f"{d}/.memory")
    g2 = store2.get("fact")
    assert g2["session_id"] == "call-123" and g2["turn_id"] == 7 and isinstance(g2["turn_id"], int)
    # search 结果也带引用 + score
    hits = store2.search("事实", top_k=1)
    assert hits[0]["session_id"] == "call-123" and "score" in hits[0]
    print(f"  引用字段写入/落盘/重载/搜索均保留: session={g2['session_id']}, turn={g2['turn_id']}")
    shutil.rmtree(d)
    print("✅ 引用字段正常\n")


def test_backward_compat():
    print("=" * 60)
    print("测试: 旧格式文件 (无引用字段) 向后兼容")
    print("=" * 60)
    store, d = _store("test_mem_compat")
    # 手写一个旧格式 memory 文件 (只有 name/description/type/created)
    mem_dir = d / ".memory"
    (mem_dir / "old.md").write_text(
        "---\nname: old\ndescription: 旧记忆\ntype: user\ncreated: 2026-01-01T00:00:00\n---\n\n旧正文\n",
        encoding="utf-8")
    store2 = MemoryStore(memory_dir=f"{d}/.memory")
    got = store2.get("old")
    assert got["session_id"] == "s0" and got["turn_id"] == 0   # 默认值
    assert got["body"] == "旧正文"
    assert store2.search("旧记忆")                            # 仍可搜索
    print(f"  旧文件加载: session_id={got['session_id']}, turn_id={got['turn_id']} (默认)")
    shutil.rmtree(d)
    print("✅ 向后兼容正常\n")


def test_default_citation():
    print("=" * 60)
    print("测试: 不传引用字段时用默认值 (旧调用兼容)")
    print("=" * 60)
    store, d = _store("test_mem_default")
    store.save("plain", "普通记忆", "user", "body")   # 4 位置参数, 不传引用
    got = store.get("plain")
    assert got["session_id"] == "s0" and got["turn_id"] == 0
    print("  4 参数旧调用仍正常, 引用默认 s0/0")
    shutil.rmtree(d)
    print("✅ 默认引用正常\n")


if __name__ == "__main__":
    test_search_relevance()
    test_search_chinese_and_topk()
    test_citation_fields()
    test_backward_compat()
    test_default_citation()
    print("=" * 60)
    print("全部 14·07 记忆搜索/引用测试通过 ✅")
    print("=" * 60)
