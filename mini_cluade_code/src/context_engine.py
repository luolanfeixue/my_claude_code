"""
11·05 Context Engineering — 上下文工程四能力。

在 my_claude_code 现有结构上增加:
  1. 每成分预算分配 (ContextBudget): 系统提示/工具/历史/检索/查询 各自限额,
     全局 available = 窗口 - 生成预留; 超额截断; 报告占比与浪费 (>30%)。
  2. 相关性过滤 (filter_relevant): 按 query 词重叠打分, 丢掉低分检索项。
  3. lost-in-the-middle 重排 (reorder_lost_in_middle): 高分放两端, 低分放中间。
  4. 工具剪枝 (prune_tools): 按 query 意图只放相关工具, 省 60-80% 工具 token。

设计原则: 纯函数 + 一个 ContextEngine 门面, 不改现有 tools/pipeline 行为。
token 估算对中英混合做近似 (CJK 按字, 其余按词×1.3), 不依赖真实 tokenizer。
"""
import json
import re
from collections import OrderedDict

# ---------------------------------------------------------------------------
# token 估算 (中英混合近似)
# ---------------------------------------------------------------------------

_CJK = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")


def count_tokens(text) -> int:
    if not text:
        return 0
    if not isinstance(text, str):
        text = json.dumps(text, ensure_ascii=False)
    cjk = len(_CJK.findall(text))
    rest = _CJK.sub(" ", text)
    words = len(rest.split())
    return cjk + int(words * 1.3)


# ---------------------------------------------------------------------------
# 1. 每成分预算分配
# ---------------------------------------------------------------------------

class ContextBudget:
    def __init__(self, max_tokens=128000, generation_reserve=4000):
        self.max_tokens = max_tokens
        self.generation_reserve = generation_reserve
        self.available = max_tokens - generation_reserve
        self.allocations = OrderedDict()

    def allocate(self, component, content, max_tokens=None):
        """给某成分分配内容, 受成分上限与全局剩余双重约束, 超额按词截断。"""
        tokens = count_tokens(content)
        if max_tokens and tokens > max_tokens:
            content = self._truncate(content, max_tokens)
            tokens = count_tokens(content)
        used = sum(self.allocations.values())
        if used + tokens > self.available:
            allowed = self.available - used
            if allowed <= 0:
                self.allocations[component] = 0
                return "", 0
            content = self._truncate(content, allowed)
            tokens = count_tokens(content)
        self.allocations[component] = tokens
        return content, tokens

    @staticmethod
    def _truncate(content, target_tokens):
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        if count_tokens(content) <= target_tokens:
            return content
        ratio = target_tokens / max(count_tokens(content), 1)
        content = content[:max(int(len(content) * ratio), 1)]
        # 比例粗截后仍可能超额, 逐步收敛到目标以内
        while content and count_tokens(content) > target_tokens:
            content = content[:max(int(len(content) * 0.9), 1)]
        return content

    def remaining(self):
        return self.available - sum(self.allocations.values())

    def utilization(self):
        return sum(self.allocations.values()) / self.max_tokens

    def waste_flags(self, threshold=0.30):
        """占用超过窗口 threshold 的成分 -> 建议压缩策略。"""
        suggest = {
            "tools": "工具剪枝 (prune_tools)",
            "conversation_history": "历史摘要 (compress_if_long)",
            "retrieved_context": "相关性过滤 + 重排",
            "system_prompt": "精简系统提示",
        }
        flags = []
        for comp, tok in self.allocations.items():
            if tok / self.max_tokens > threshold:
                flags.append((comp, tok, suggest.get(comp, "压缩")))
        return flags

    def report(self):
        used = sum(self.allocations.values())
        lines = [f"Context Budget ({self.max_tokens:,} 窗口)", "-" * 50]
        for comp, tok in self.allocations.items():
            pct = tok / self.max_tokens * 100
            lines.append(f"  {comp:<22} {tok:>7} tokens ({pct:>5.1f}%)")
        lines.append("-" * 50)
        lines.append(f"  {'已用':<22} {used:>7} tokens ({used/self.max_tokens*100:.1f}%)")
        lines.append(f"  {'生成预留':<20} {self.generation_reserve:>7} tokens")
        lines.append(f"  {'剩余':<22} {self.remaining():>7} tokens")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 2. 相关性过滤  +  3. lost-in-the-middle 重排
# ---------------------------------------------------------------------------

def score_relevance(query, texts):
    """query 词集合与每个文本词集合的重叠率 (对中文按字切)。"""
    def tokens(s):
        s = s.lower()
        cjk = _CJK.findall(s)
        words = _CJK.sub(" ", s).split()
        return set(cjk) | set(words)
    q = tokens(query)
    scores = []
    for t in texts:
        d = tokens(t)
        scores.append(round(len(q & d) / len(q), 3) if q else 0.0)
    return scores


def filter_relevant(items, query, threshold=0.05, key=None):
    """丢掉低于阈值的检索项。items 可为字符串列表或 dict 列表 (key 取文本)。"""
    texts = [(it[key] if key else it) for it in items]
    scores = score_relevance(query, texts)
    kept = [it for it, s in zip(items, scores) if s >= threshold]
    kept_scores = [s for s in scores if s >= threshold]
    return kept, kept_scores


def reorder_lost_in_middle(items, scores):
    """高分放开头和结尾, 低分放中间 (模型对两端注意力高)。"""
    paired = sorted(zip(scores, items), key=lambda x: x[0], reverse=True)
    ordered = [it for _, it in paired]
    if len(ordered) <= 2:
        return ordered
    first = ordered[::2]
    second = ordered[1::2]
    second.reverse()
    return first + second


# ---------------------------------------------------------------------------
# 4. 工具剪枝
# ---------------------------------------------------------------------------

# 33 个工具按职责归类 (与 src/tools.py 的 TOOLS 对应)
TOOL_CATEGORIES = {
    "calculator": ["compute"],
    "read_file": ["files"], "write_file": ["files"],
    "run_shell": ["system"], "background_run": ["system"], "background_check": ["system"],
    "todo": ["planning"], "task_create": ["planning"], "task_update": ["planning"],
    "task_get": ["planning"], "task_list": ["planning"],
    "task_add_dependency": ["planning"], "task_complete": ["planning"],
    "task": ["subagent"],
    "spawn_teammate": ["team"], "send_to_teammate": ["team"], "list_teammates": ["team"],
    "shutdown_teammate": ["team"], "request_shutdown": ["team"], "respond_shutdown": ["team"],
    "submit_plan": ["team"], "review_plan": ["team"], "list_requests": ["team"],
    "spawn_autonomous_teammate": ["team"], "claim_task": ["team"],
    "scan_claimable_tasks": ["team"], "read_claim_events": ["team"],
    "load_skill": ["skills"], "list_skills": ["skills"],
    "save_memory": ["memory"], "get_memory": ["memory"],
    "list_memories": ["memory"], "delete_memory": ["memory"],
}

INTENT_KEYWORDS = {
    "compute": ["计算", "算", "加", "减", "乘", "除", "calculate", "math", "sum"],
    "files": ["文件", "读取", "写入", "读", "写", "file", "read", "write"],
    "system": ["命令", "执行", "运行", "后台", "shell", "command", "run", "background"],
    "planning": ["任务", "计划", "规划", "待办", "进度", "依赖", "task", "plan", "todo"],
    "subagent": ["子任务", "子智能体", "外包", "探索", "subagent", "delegate"],
    "team": ["队友", "团队", "协作", "认领", "审批", "关机", "派活", "teammate", "team", "claim"],
    "skills": ["技能", "知识包", "skill"],
    "memory": ["记忆", "记住", "记得", "偏好", "保存", "memory", "remember"],
}


def classify_intent(query):
    q = query.lower()
    scores = {}
    for intent, kws in INTENT_KEYWORDS.items():
        s = sum(1 for kw in kws if kw in q)
        if s > 0:
            scores[intent] = s
    if not scores:
        return []
    mx = max(scores.values())
    return [i for i, s in scores.items() if s >= mx * 0.5]


def prune_tools(tools, query, keep_names=(), token_budget=2000):
    """按意图剪枝工具。

    - 命中意图的工具优先; keep_names (历史已调用过的工具) 强制保留, 保证历史合法。
    - 无意图命中时不剪枝 (返回全部), 避免误删未知查询需要的工具。
    - token_budget 内按相关度装入; keep_names 不受预算限制。
    返回剪枝后的工具列表 (保持原顺序)。
    """
    intents = classify_intent(query)
    keep = set(keep_names)
    if not intents:
        return list(tools)  # 无意图 -> 不剪枝
    relevant, forced = [], []
    for t in tools:
        name = t.get("name", "")
        cats = TOOL_CATEGORIES.get(name, [])
        if name in keep:
            forced.append(t)
        elif any(c in intents for c in cats):
            relevant.append(t)
    # 预算内装入相关工具 (forced 始终保留)
    used = sum(count_tokens(json.dumps(t, ensure_ascii=False)) for t in forced)
    selected = list(forced)
    for t in relevant:
        cost = count_tokens(json.dumps(t, ensure_ascii=False))
        if used + cost <= token_budget:
            selected.append(t)
            used += cost
    sel_names = {t.get("name") for t in selected}
    return [t for t in tools if t.get("name") in sel_names]


# ---------------------------------------------------------------------------
# 门面: 把四能力串成一次上下文组装
# ---------------------------------------------------------------------------

class ContextEngine:
    def __init__(self, max_tokens=128000, generation_reserve=4000,
                 tool_budget=2000, relevance_threshold=0.05):
        self.max_tokens = max_tokens
        self.generation_reserve = generation_reserve
        self.tool_budget = tool_budget
        self.relevance_threshold = relevance_threshold

    def prepare_attachments(self, attachments, query):
        """对检索/记忆附件做 相关性过滤 + lost-in-middle 重排。"""
        if not attachments:
            return []
        kept, scores = filter_relevant(
            attachments, query, self.relevance_threshold, key="body")
        return reorder_lost_in_middle(kept, scores)

    def assemble(self, query, tools, system_prompt="", history_text="",
                 attachments=None, keep_names=()):
        """一次组装: 剪枝工具 + 过滤重排附件 + 每成分预算。返回决策 dict。"""
        pruned = prune_tools(tools, query, keep_names=keep_names,
                             token_budget=self.tool_budget)
        prep_attachments = self.prepare_attachments(attachments or [], query)

        budget = ContextBudget(self.max_tokens, self.generation_reserve)
        budget.allocate("system_prompt", system_prompt, max_tokens=2000)
        budget.allocate("tools", json.dumps(pruned, ensure_ascii=False),
                        max_tokens=self.tool_budget)
        if prep_attachments:
            budget.allocate("retrieved_context",
                            "\n".join(a.get("body", "") for a in prep_attachments),
                            max_tokens=4000)
        budget.allocate("conversation_history", history_text, max_tokens=8000)
        budget.allocate("user_query", query, max_tokens=500)

        return {
            "tools": pruned,
            "attachments": prep_attachments,
            "budget": budget,
            "report": budget.report(),
            "waste": budget.waste_flags(),
            "tools_before": len(tools),
            "tools_after": len(pruned),
        }
