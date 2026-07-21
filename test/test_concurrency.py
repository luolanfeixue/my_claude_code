"""
测试并发执行逻辑：验证 safe 工具并发、unsafe 工具串行。
直接运行: cd my_agent && python test_concurrency.py
"""
import time
import sys
from pathlib import Path

# 让脚本能直接导入 mini_agent
sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_agent.tools import partition_tool_calls, run_tool
from mini_agent.context import ToolUseContext, TrackedTool
from mini_agent.agent import MiniAgent


class MockToolBlock:
    """模拟 Anthropic SDK 返回的 tool_use block"""
    def __init__(self, tool_id, name, input_data):
        self.id = tool_id
        self.name = name
        self.input = input_data
        self.type = "tool_use"


def test_partition():
    """测试 1: 分批逻辑是否正确"""
    print("=" * 60)
    print("测试 1: partition_tool_calls 分批逻辑")
    print("=" * 60)

    blocks = [
        MockToolBlock("t1", "calculator", {"expr": "1+1"}),
        MockToolBlock("t2", "read_file",  {"path": "a.txt"}),
        MockToolBlock("t3", "write_file", {"path": "b.txt", "content": "x"}),
        MockToolBlock("t4", "run_shell",  {"cmd": "echo hi"}),
        MockToolBlock("t5", "calculator", {"expr": "2+2"}),
        MockToolBlock("t6", "read_file",  {"path": "c.txt"}),
    ]

    batches = partition_tool_calls(blocks)

    print(f"\n输入 {len(blocks)} 个工具块，分出 {len(batches)} 个批次:\n")

    for i, batch in enumerate(batches, 1):
        names = [b.name for b in batch["blocks"]]
        mode = "并发" if batch["is_concurrency_safe"] else "串行"
        print(f"  批次 {i}: [{mode}] {names}")

    # 验证
    assert len(batches) == 4, f"应为 4 批，实际 {len(batches)}"
    assert batches[0]["is_concurrency_safe"] is True
    assert len(batches[0]["blocks"]) == 2  # calculator + read_file
    assert batches[1]["is_concurrency_safe"] is False  # write_file
    assert batches[2]["is_concurrency_safe"] is False  # run_shell
    assert batches[3]["is_concurrency_safe"] is True
    assert len(batches[3]["blocks"]) == 2  # calculator + read_file

    print("\n✅ 分批逻辑正确\n")


def test_concurrent_timing():
    """测试 2: safe 工具是否真的并发执行（用延迟模拟耗时）"""
    print("=" * 60)
    print("测试 2: 并发执行计时（safe 工具应并行）")
    print("=" * 60)

    # 创建临时文件供 read_file 使用
    test_dir = Path("test_workspace")
    test_dir.mkdir(exist_ok=True)
    (test_dir / "test.txt").write_text("hello world")

    ctx = ToolUseContext(cwd=str(test_dir))

    # 模拟 3 个 read_file（safe），如果串行会 ~3s，并发应 ~1s
    blocks = [
        MockToolBlock("r1", "read_file", {"path": "test.txt"}),
        MockToolBlock("r2", "read_file", {"path": "test.txt"}),
        MockToolBlock("r3", "read_file", {"path": "test.txt"}),
    ]

    # 用一个简单的 MiniAgent（不调用 LLM）
    agent = MiniAgent.__new__(MiniAgent)
    agent.ctx = ctx
    agent.trace = type('FakeTrace', (), {'log': lambda self, *a: None})()
    agent.dangerous = set()

    # 在 _execute_single_tool 里加个 sleep 模拟耗时
    original_execute = agent._execute_single_tool
    def slow_execute(tracked):
        time.sleep(0.5)  # 模拟 0.5s 耗时
        return original_execute(tracked)
    agent._execute_single_tool = slow_execute

    start = time.time()
    results = agent._execute_tools(blocks)
    elapsed = time.time() - start

    print(f"\n3 个 read_file (每个 0.5s):")
    print(f"  串行预期: ~1.5s")
    print(f"  并发预期: ~0.5s")
    print(f"  实际耗时: {elapsed:.2f}s")

    if elapsed < 1.0:
        print("✅ safe 工具确实并发执行\n")
    else:
        print("⚠️  safe 工具似乎没有并发（耗时过长）\n")

    # 验证结果顺序正确
    ids = [r["tool_use_id"] for r in results]
    assert ids == ["r1", "r2", "r3"], f"结果顺序错误: {ids}"
    print("✅ 结果按原始顺序返回\n")

    # 清理
    (test_dir / "test.txt").unlink()
    test_dir.rmdir()


def test_serial_timing():
    """测试 3: unsafe 工具是否真的串行执行"""
    print("=" * 60)
    print("测试 3: 串行执行计时（unsafe 工具应串行）")
    print("=" * 60)

    test_dir = Path("test_workspace")
    test_dir.mkdir(exist_ok=True)
    ctx = ToolUseContext(cwd=str(test_dir))

    # 模拟 2 个 write_file（unsafe），必须串行
    blocks = [
        MockToolBlock("w1", "write_file", {"path": "tmp1.txt", "content": "a"}),
        MockToolBlock("w2", "write_file", {"path": "tmp2.txt", "content": "b"}),
    ]

    agent = MiniAgent.__new__(MiniAgent)
    agent.ctx = ctx
    agent.trace = type('FakeTrace', (), {'log': lambda self, *a: None})()
    agent.dangerous = set()

    original_execute = agent._execute_single_tool
    def slow_execute(tracked):
        time.sleep(0.3)
        return original_execute(tracked)
    agent._execute_single_tool = slow_execute

    start = time.time()
    results = agent._execute_tools(blocks)
    elapsed = time.time() - start

    print(f"\n2 个 write_file (每个 0.3s):")
    print(f"  串行预期: ~0.6s")
    print(f"  实际耗时: {elapsed:.2f}s")

    if elapsed >= 0.5:
        print("✅ unsafe 工具确实串行执行\n")
    else:
        print("⚠️  unsafe 工具似乎没有串行（耗时过短）\n")

    # 验证文件已写入
    assert (test_dir / "tmp1.txt").exists()
    assert (test_dir / "tmp2.txt").exists()
    print("✅ 文件都已正确写入\n")

    # 清理
    (test_dir / "tmp1.txt").unlink()
    (test_dir / "tmp2.txt").unlink()
    test_dir.rmdir()


def test_mixed():
    """测试 4: 混合批次 - safe + unsafe 交替"""
    print("=" * 60)
    print("测试 4: 混合批次执行")
    print("=" * 60)

    test_dir = Path("test_workspace")
    test_dir.mkdir(exist_ok=True)
    (test_dir / "src.txt").write_text("source content")
    ctx = ToolUseContext(cwd=str(test_dir))

    # read(safe) -> write(unsafe) -> read(safe)
    blocks = [
        MockToolBlock("m1", "read_file",  {"path": "src.txt"}),
        MockToolBlock("m2", "write_file", {"path": "dst.txt", "content": "new"}),
        MockToolBlock("m3", "read_file",  {"path": "dst.txt"}),
    ]

    agent = MiniAgent.__new__(MiniAgent)
    agent.ctx = ctx
    agent.trace = type('FakeTrace', (), {'log': lambda self, *a: None})()
    agent.dangerous = set()

    results = agent._execute_tools(blocks)

    print(f"\n执行顺序: read_file -> write_file -> read_file")
    print(f"结果顺序: {[r['tool_use_id'] for r in results]}")

    # 验证结果顺序
    ids = [r["tool_use_id"] for r in results]
    assert ids == ["m1", "m2", "m3"], f"顺序错误: {ids}"

    # 验证 m3 读到了 m2 写入的内容（说明 write 在 m3 之前完成）
    m3_content = results[2]["content"]
    assert "new" in m3_content, f"m3 没读到 m2 写入的内容: {m3_content}"

    print("✅ 混合批次正确执行，write_file 在后续 read_file 之前完成\n")

    # 清理
    (test_dir / "src.txt").unlink()
    (test_dir / "dst.txt").unlink()
    test_dir.rmdir()


if __name__ == "__main__":
    test_partition()
    test_concurrent_timing()
    test_serial_timing()
    test_mixed()
    print("=" * 60)
    print("全部测试通过 ✅")
    print("=" * 60)
