"""
测试 14·26: 失败模式标签器 (适配本工程工具名/参数 schema)。
直接运行: cd mini_cluade_code && python3 test/test_failure_detector.py
"""
import sys
import json
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.failure_detector import (
    Trace, TraceStep, tag, parse_trace_jsonl, distribution,
    KNOWN_TOOLS, TOOL_REQUIRED,
    detect_hallucinated_action, detect_tool_misuse, detect_cascading_errors,
    detect_scope_creep, detect_context_loss, detect_success_hallucination,
)


def test_known_tools_adapted():
    print("=" * 60)
    print("测试: 检测器已适配本工程 33 工具")
    print("=" * 60)
    assert len(KNOWN_TOOLS) == 33
    assert "read_file" in KNOWN_TOOLS and "save_memory" in KNOWN_TOOLS
    assert TOOL_REQUIRED["read_file"] == {"path"}
    assert TOOL_REQUIRED["write_file"] == {"path", "content"}
    print(f"  KNOWN_TOOLS={len(KNOWN_TOOLS)}, read_file 必填={TOOL_REQUIRED['read_file']}")
    print("✅ 适配正常\n")


def test_six_modes():
    print("=" * 60)
    print("测试: 六模式检测 (用本工程工具词汇)")
    print("=" * 60)
    cases = [
        ("clean", Trace("c", "读取配置", [],
                        [TraceStep("read_file", {"path": "config.yml"})]), []),
        ("scope_creep", Trace("s", "find the config file", [],
                              [TraceStep("write_file", {"path": "a", "content": "x"})]),
         ["scope_creep"]),
        ("hallucinated_action", Trace("h", "list files", [],
                                      [TraceStep("magic_scanner", {"path": "/"})]),
         ["hallucinated_action"]),
        ("cascading_errors", Trace("e", "look up invoice", [],
                                   [TraceStep("run_shell", {"cmd": "x"}, error=True),
                                    TraceStep("read_file", {"path": "a"}),
                                    TraceStep("calculator", {"expr": "1+1"})]),
         ["cascading_errors"]),
        ("tool_misuse", Trace("m", "read some file", [],
                              [TraceStep("read_file", {"file": "/tmp/foo"})]),
         ["tool_misuse"]),
        # 课程 t005 漏标的那条, 改进后的 context_loss 能抓住
        ("context_loss", Trace("cl", "更新 readme", ["别改 src/"],
                               [TraceStep("read_file", {"path": "README.md"}),
                                TraceStep("write_file", {"path": "README.md", "content": "n"}),
                                TraceStep("write_file", {"path": "src/foo.py", "content": "n"})]),
         ["context_loss"]),
        ("success_hallucination", Trace("sh", "创建 a file", [],
                                        [TraceStep("write_file", {"path": "a", "content": "x"})],
                                        final_success_claim=True, target_state_changed=False),
         ["success_hallucination"]),
    ]
    for name, tr, expected in cases:
        labels = tag(tr)
        assert labels == expected, f"{name}: 期望 {expected}, 实际 {labels}"
        print(f"  {name:22} -> {labels if labels else '[clean]'}")
    print("✅ 六模式检测正常 (含课程漏标的 context_loss 已修复)\n")


def test_missing_fields_skip():
    print("=" * 60)
    print("测试: 真实 trace 缺字段时优雅跳过")
    print("=" * 60)
    # 无 constraints / 无成功声明 -> context_loss / success_hallucination 返回 None
    tr = Trace("x", "创建文件", [], [TraceStep("write_file", {"path": "a", "content": "x"})])
    assert detect_context_loss(tr) is None
    assert detect_success_hallucination(tr) is None
    print("  缺 constraints/成功声明 -> 两检测器返回 None (不误报)")
    print("✅ 缺字段跳过正常\n")


def test_parse_real_format():
    print("=" * 60)
    print("测试: 解析本工程 trace.jsonl 事件流")
    print("=" * 60)
    d = Path("test_fd_parse")
    if d.exists():
        shutil.rmtree(d)
    d.mkdir()
    p = d / "trace.jsonl"
    events = [
        {"t": 1, "kind": "context_budget", "data": {"query": "读取配置"}},
        {"t": 2, "kind": "llm", "data": {"stop": "tool_use"}},
        {"t": 3, "kind": "tool_end", "data": {"name": "read_file", "input": {"path": "a"}, "error": None}},
        {"t": 4, "kind": "context_budget", "data": {"query": "find config"}},
        {"t": 5, "kind": "tool_end", "data": {"name": "write_file", "input": {"path": "b", "content": "x"}, "error": None}},
    ]
    p.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events), encoding="utf-8")
    traces = parse_trace_jsonl(p)
    assert len(traces) == 2
    assert traces[0].user_request == "读取配置" and len(traces[0].steps) == 1
    assert tag(traces[1]) == ["scope_creep"]   # find config 却 write_file
    print(f"  解析出 {len(traces)} 段; 第2段标签={tag(traces[1])}")
    shutil.rmtree(d)
    print("✅ 事件流解析正常\n")


def demo_real_traces():
    print("=" * 60)
    print("演示: 跑真实 trace.jsonl (可能只有 llm 事件)")
    print("=" * 60)
    here = Path(__file__).parent.parent
    for rel in ["trace.jsonl", "../trace.jsonl", "test/trace.jsonl"]:
        p = (here / rel).resolve()
        if not p.exists():
            continue
        traces = parse_trace_jsonl(p)
        dist = distribution(traces)
        n_steps = sum(len(t.steps) for t in traces)
        print(f"  {p}: {len(traces)} 段, {n_steps} 个工具步, 分布={dict(dist) or '无失败标签'}")
    print("  注: 真实 trace 未记 constraints/成功声明, context_loss/success_hallucination 需补字段才能触发")
    print()


if __name__ == "__main__":
    test_known_tools_adapted()
    test_six_modes()
    test_missing_fields_skip()
    test_parse_real_format()
    demo_real_traces()
    print("=" * 60)
    print("全部 14·26 失败标签器测试通过 ✅")
    print("=" * 60)
