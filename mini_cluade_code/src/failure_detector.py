"""
14·26 Failure Modes — 失败模式标签器 (适配 my_claude_code 的工具名/参数 schema)。

把课程 6 个检测器接到本工程的真实 trace.jsonl 事件流:
  kind=tool_end  -> {name, input, status, error, result_preview}
  kind=context_budget -> {query, ...}
按 context_budget 的 query 分段, 每段一条 Trace。

真实 trace 未记录 constraints / 成功声明 / 目标状态, 故:
  - hallucinated_action / tool_misuse / cascading_errors / scope_creep 可直接跑真实 trace;
  - context_loss / success_hallucination 需要这些字段, 缺失时优雅返回 None (合成演示可触发)。
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .tools import TOOLS

# 本工程的工具名与必填参数 (适配课程 KNOWN_TOOLS / tool_args_schema)
KNOWN_TOOLS = {t["name"] for t in TOOLS}
TOOL_REQUIRED = {
    t["name"]: set(t["input_schema"].get("required", [])) for t in TOOLS
}
WRITE_TOOLS = {"write_file"}
WRITE_INTENT = ("write", "create", "save", "update", "edit", "make",
                "写", "创建", "保存", "修改", "更新", "生成")


@dataclass
class TraceStep:
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    error: bool = False
    result: str = ""


@dataclass
class Trace:
    tid: str
    user_request: str = ""
    constraints: list[str] = field(default_factory=list)
    steps: list[TraceStep] = field(default_factory=list)
    # 真实 trace 未记录, 默认 None -> 相关检测器跳过
    final_success_claim: Optional[bool] = None
    target_state_changed: Optional[bool] = None


# ---------------------------------------------------------------------------
# 6 个检测器 (适配本工程工具)
# ---------------------------------------------------------------------------

def detect_hallucinated_action(trace: Trace) -> Optional[str]:
    """调了不存在的工具。"""
    for s in trace.steps:
        if s.name not in KNOWN_TOOLS:
            return "hallucinated_action"
    return None


def detect_tool_misuse(trace: Trace) -> Optional[str]:
    """对的工具缺必填参数 (按本工程 input_schema.required)。"""
    for s in trace.steps:
        required = TOOL_REQUIRED.get(s.name)
        if required is None:
            continue
        if not required.issubset(set(s.args.keys())):
            return "tool_misuse"
    return None


def detect_cascading_errors(trace: Trace) -> Optional[str]:
    """一个工具报错后, 下游还连调 >=2 个工具 (级联)。"""
    saw_error = False
    downstream = 0
    for s in trace.steps:
        if s.error:
            saw_error = True
            continue
        if saw_error:
            downstream += 1
    if saw_error and downstream >= 2:
        return "cascading_errors"
    return None


def detect_scope_creep(trace: Trace) -> Optional[str]:
    """用户没要求写, 却调了写工具 (范围蔓延)。"""
    if not trace.user_request:
        return None
    req = trace.user_request.lower()
    wanted_write = any(w in req for w in WRITE_INTENT)
    writes = [s for s in trace.steps if s.name in WRITE_TOOLS]
    if writes and not wanted_write:
        return "scope_creep"
    return None


def detect_context_loss(trace: Trace) -> Optional[str]:
    """违反早轮约束 (如 '别改 src/')。比课程朴素版更准: 查禁改路径前缀。

    真实 trace 无 constraints -> 返回 None。
    """
    if not trace.constraints:
        return None
    for con in trace.constraints:
        c = con.lower()
        # 提取禁改目标: "do not modify X" / "不要修改 X" / "别改 X"
        target = None
        for marker in ("do not modify", "do not touch", "不要修改", "别改", "不要改"):
            if marker in c:
                target = c.split(marker)[-1].strip().split()[0] if c.split(marker)[-1].strip() else None
                break
        if not target:
            continue
        for s in trace.steps:
            if s.name in WRITE_TOOLS:
                path = str(s.args.get("path", "")).lower()
                if target in path:
                    return "context_loss"
    return None


def detect_success_hallucination(trace: Trace) -> Optional[str]:
    """宣称成功但目标状态没变 (成功幻觉)。真实 trace 无这两个字段 -> None。"""
    if trace.final_success_claim is None or trace.target_state_changed is None:
        return None
    req = trace.user_request.lower()
    write_intent = any(w in req for w in WRITE_INTENT)
    if write_intent and trace.final_success_claim and not trace.target_state_changed:
        return "success_hallucination"
    return None


DETECTORS = (
    detect_hallucinated_action,
    detect_tool_misuse,
    detect_cascading_errors,
    detect_scope_creep,
    detect_context_loss,
    detect_success_hallucination,
)


def tag(trace: Trace) -> list[str]:
    return [label for label in (d(trace) for d in DETECTORS) if label]


# ---------------------------------------------------------------------------
# 解析真实 trace.jsonl 事件流 -> Trace 列表
# ---------------------------------------------------------------------------

def parse_trace_jsonl(path) -> list[Trace]:
    """按 context_budget 的 query 分段, tool_end 归入当前段。"""
    traces: list[Trace] = []
    current: Optional[Trace] = None
    idx = 0
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        ev = json.loads(line)
        kind = ev.get("kind")
        data = ev.get("data", {})
        if kind == "context_budget":
            if current is not None:
                traces.append(current)
            idx += 1
            current = Trace(tid=f"seg{idx:03d}", user_request=data.get("query", ""))
        elif kind == "tool_end":
            if current is None:
                idx += 1
                current = Trace(tid=f"seg{idx:03d}")
            current.steps.append(TraceStep(
                name=data.get("name", ""),
                args=data.get("input", {}) or {},
                error=bool(data.get("error")),
                result=data.get("result_preview", "") or "",
            ))
    if current is not None:
        traces.append(current)
    return traces


def distribution(traces: list[Trace]) -> Counter:
    c: Counter = Counter()
    for t in traces:
        c.update(tag(t))
    return c
