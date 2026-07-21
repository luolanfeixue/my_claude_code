"""
协作全流程测试：Lead → Teammate → Subagent + 任务认领 (s04 + s15 + s17)

业务场景: 安全审计任务
  - Lead 接到"对 mini_agent 做安全审计"的复杂任务
  - Lead 创建两个 teammate:
      - "scanner": 负责扫描并委托 subagent 做深度精读
      - "fixer": 负责认领任务后委托 subagent 生成补丁
  - Lead 创建任务, 队友自治认领 (s17)
  - Subagent (s04) 在干净上下文中完成任务

测试特性:
  - 全部走 mock (不调真实 LLM), 用 monkeypatch 替换 client
  - 验证消息路由、上下文隔离、认领原子性、委派链可追溯
"""
import sys
import time
import shutil
import threading
import json
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_agent.subagent import SubagentRunner
from mini_agent.teammate import TeammateManager, Teammate
from mini_agent.autonomous import (
    ClaimEventLog, ClaimLock, AutonomousTeammate, is_claimable_task
)
from mini_agent.task import TaskManager


# ---------------------------------------------------------------------------
# 通用: 构造 mock LLM client
# ---------------------------------------------------------------------------

def make_mock_client(scenario):
    """根据 scenario 字典返回预设响应的 mock client。

    scenario = {
        "scanner_triage": "<summary text>",   # 精读 subagent 的输出
        "fixer_patch":   "<patch text>",      # 修复 subagent 的输出
        ...
    }
    """
    client = MagicMock()

    def mock_create(**kwargs):
        # 找到 messages 最后一条 user content
        messages = kwargs.get("messages", [])
        last_user = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                content = m.get("content", "")
                if isinstance(content, list):
                    for c in content:
                        if isinstance(c, dict) and c.get("type") == "text":
                            last_user = c.get("text", "")
                            break
                else:
                    last_user = content
                break

        # 根据 system + user 决定返回哪段预设
        system = kwargs.get("system", "")
        response = MagicMock()
        response.stop_reason = "end_turn"
        response.usage.input_tokens = 100
        response.usage.output_tokens = 50
        text = scenario.get("default", "mock result")

        if "scanner" in system.lower() and "精读" in last_user:
            text = scenario.get("scanner_triage", "scanner_triage mock")
        elif "fixer" in system.lower() and "补丁" in last_user:
            text = scenario.get("fixer_patch", "fixer_patch mock")
        elif "scanner" in system.lower():
            text = scenario.get("scanner_initial", "scan done, 3 vulns found")
        elif "fixer" in system.lower():
            text = scenario.get("fixer_initial", "fixer ready")

        # Anthropic SDK 风格: content 是 block 列表
        text_block = MagicMock()
        text_block.type = "text"
        text_block.text = text
        response.content = [text_block]
        return response

    client.messages.create = mock_create
    return client


# ---------------------------------------------------------------------------
# 场景
# ---------------------------------------------------------------------------

class SecurityAuditScenario:
    """Lead → Scanner Teammate + Fixer Teammate + Subagent 协作.

    工作流:
      1. Lead 启动, 创建任务 (#1 扫描, #2 修复)
      2. Spawn "scanner" teammate -> 自动认领 #1 -> 委托 subagent 精读
      3. Spawn "fixer" teammate -> 自动认领 #2 -> 委托 subagent 修补丁
      4. Subagent 在干净上下文完成, 返回摘要
      5. Lead 通过 claim_events 验证全链路
    """

    def __init__(self, test_dir):
        self.test_dir = test_dir
        if Path(test_dir).exists():
            shutil.rmtree(test_dir)

        # mock client
        self.client = make_mock_client({
            "scanner_triage": "确认 #TS001 是真阳性: SQL 注入, 出现在 line 42",
            "scanner_initial": "扫描完成, 3 个漏洞待处理",
            "fixer_patch": "已修复 SQL 注入, 添加参数化查询",
            "fixer_initial": "fixer ready",
        })

        # 任务系统
        self.task_mgr = TaskManager(tasks_dir=f"{test_dir}/.tasks")
        self.claim_log = ClaimEventLog(log_path=f"{test_dir}/.tasks/claim_events.jsonl")
        self.claim_lock = ClaimLock()

        # 队友系统
        self.team_mgr = TeammateManager(
            team_dir=f"{test_dir}/.team",
            client=self.client,
            max_idle_seconds=10,
        )

        # trace 记录
        self.trace = []

    # -------- Lead 操作 --------

    def lead_setup_tasks(self):
        """Lead 创建任务板。"""
        t1 = self.task_mgr.create(
            "扫描代码库安全漏洞",
            description="SCA + SAST 全量扫描",
            claim_role="scanner",
        )
        t2 = self.task_mgr.create(
            "修复高危漏洞",
            description="基于扫描结果生成补丁",
            claim_role="fixer",
        )
        # 建立依赖: t1 -> t2 (t2 被 t1 阻塞)
        self.task_mgr.add_dependency(t1["id"], t2["id"])
        t2 = self.task_mgr.get(t2["id"])  # 重新读取拿到最新 blockedBy
        self.trace.append(("lead", "task_create", [t1["id"], t2["id"]]))
        return t1, t2

    def lead_spawn_teammates(self, t1, t2):
        """Lead spawn 两个 teammate。

        注意: 这里我们不用 TeammateManager.spawn (它会启线程跑 LLM),
        而是用 Teammate 对象手工调度, 方便测试控制。
        """
        # 复用 helper 模拟 lead 的 spawn 决策
        scanner = Teammate(
            name="scanner", role="scanner",
            prompt="扫描 mini_agent 代码库的安全漏洞",
            system="你是 scanner teammate, 负责安全扫描。",
            tools=[],
            client=self.client, model="deepseek-v4-flash",
            manager=self.team_mgr, run_tool_fn=None,
            max_idle_seconds=10,
        )
        # 手工写入名册
        self.team_mgr.config["members"].append({"name": "scanner", "role": "scanner", "status": "working"})
        self.team_mgr._save_config()

        fixer = Teammate(
            name="fixer", role="fixer",
            prompt="根据扫描结果生成修复补丁",
            system="你是 fixer teammate, 负责漏洞修复。",
            tools=[],
            client=self.client, model="deepseek-v4-flash",
            manager=self.team_mgr, run_tool_fn=None,
            max_idle_seconds=10,
        )
        self.team_mgr.config["members"].append({"name": "fixer", "role": "fixer", "status": "working"})
        self.team_mgr._save_config()

        self.trace.append(("lead", "spawn_teammate", ["scanner", "fixer"]))
        return scanner, fixer

    # -------- Scanner 流程 --------

    def scanner_run(self, scanner, task_id, subagent_runner):
        """Scanner 认领任务 -> 委托 subagent 精读 -> 回传 lead。"""
        # 1. 认领任务
        with self.claim_lock:
            task = self.task_mgr.get(task_id)
            self.task_mgr.update(
                task_id,
                owner="scanner", status="in_progress",
                claimed_at=time.time(), claim_source="auto",
            )
            self.claim_log.log_claim(task_id, "scanner", "scanner", source="auto")
            self.trace.append(("scanner", "claim_task", [task_id]))

        # 2. 委托 subagent 精读 (fork: 继承 scanner 上下文)
        scanner.messages.append({"role": "user", "content": f"开始扫描任务 #{task_id}"})

        summary = subagent_runner.run(
            prompt=f"精读 task #{task_id}, 确认漏洞真伪",
            parent_messages=scanner.messages,
            run_tool_fn=None,  # mock 不调真实工具
        )
        self.trace.append(("scanner", "delegate_subagent", [task_id, summary[:30]]))

        # 3. 回传 lead: 通过 send protocol
        self.team_mgr.send(
            "scanner", "lead",
            content=f"task #{task_id} 完成: {summary}",
            msg_type="report",
            extra={"task_id": task_id, "summary": summary},
        )
        self.trace.append(("scanner", "report_to_lead", [task_id]))

        # 4. 标记完成, 解锁 fixer 任务
        self.task_mgr.complete(task_id)
        self.trace.append(("scanner", "task_complete", [task_id]))

    # -------- Fixer 流程 --------

    def fixer_run(self, fixer, task_id, subagent_runner):
        """Fixer 等待 scanner 完成 -> 认领 -> 委托 subagent 修补丁。"""
        # 1. 检查任务是否 ready
        ready = [t for t in self.task_mgr.list()
                 if is_claimable_task(t, role="fixer")]
        if not ready:
            self.trace.append(("fixer", "wait", ["no ready task"]))
            return False
        target = ready[0]

        # 2. 认领
        with self.claim_lock:
            self.task_mgr.update(
                target["id"],
                owner="fixer", status="in_progress",
                claimed_at=time.time(), claim_source="auto",
            )
            self.claim_log.log_claim(target["id"], "fixer", "fixer", source="auto")
            self.trace.append(("fixer", "claim_task", [target["id"]]))

        # 3. 委托 subagent 修补丁
        fixer.messages.append({"role": "user", "content": f"开始修复 task #{target['id']}"})
        patch = subagent_runner.run(
            prompt=f"为 task #{target['id']} 生成修复补丁",
            parent_messages=fixer.messages,
            run_tool_fn=None,
        )
        self.trace.append(("fixer", "delegate_subagent", [target["id"], patch[:30]]))

        # 4. 回传 lead
        self.team_mgr.send(
            "fixer", "lead",
            content=f"task #{target['id']} 修复完成: {patch}",
            msg_type="report",
            extra={"task_id": target["id"], "patch": patch},
        )
        self.trace.append(("fixer", "report_to_lead", [target["id"]]))

        # 5. 标记完成
        self.task_mgr.complete(target["id"])
        self.trace.append(("fixer", "task_complete", [target["id"]]))
        return True

    # -------- Lead 收尾 --------

    def lead_collect_reports(self):
        """Lead drain 邮箱, 汇总两份报告。"""
        reports = self.team_mgr.read_inbox("lead")
        self.trace.append(("lead", "collect_reports", [len(reports)]))
        return reports

    def render_trace(self):
        """渲染 trace 表格, 验证可追溯。"""
        lines = ["[Trace 协作链]"]
        for who, action, payload in self.trace:
            payload_str = str(payload)[:50]
            lines.append(f"  {who:10s} | {action:25s} | {payload_str}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 测试入口
# ---------------------------------------------------------------------------

def test_full_collaboration():
    """主测试: 完整协作流程。"""
    print("=" * 70)
    print("测试: Lead → Scanner/Scanner-Subagent → Fixer/Fixer-Subagent")
    print("=" * 70)

    scenario = SecurityAuditScenario("test_collab_dir")

    # ----- Step 1: Lead 准备任务板 -----
    t1, t2 = scenario.lead_setup_tasks()
    print(f"\n[Step 1] Lead 创建任务: #{t1['id']} 扫描, #{t2['id']} 修复 (依赖 #{t1['id']})")
    assert t1["claim_role"] == "scanner"
    assert t2["blockedBy"] == [t1["id"]]
    print("  ✅ 任务创建成功, claim_role + blockedBy 配置正确")

    # ----- Step 2: Lead spawn 队友 -----
    scanner, fixer = scenario.lead_spawn_teammates(t1, t2)
    members = scenario.team_mgr.list_members()
    print(f"\n[Step 2] Lead spawn 队友: {[m['name'] for m in members]}")
    assert len(members) == 2
    print("  ✅ 名册持久化到 .team/config.json")

    # ----- Step 3: Scanner 自治认领 + 委派 subagent -----
    subagent_runner = SubagentRunner(client=scenario.client, max_turns=5)
    print(f"\n[Step 3] Scanner 启动: 认领 #{t1['id']} → 委派 subagent 精读")
    scenario.scanner_run(scanner, t1["id"], subagent_runner)

    # 验证 1: claim_events 有 scanner 记录
    events = scenario.claim_log.read_all()
    assert len(events) == 1
    assert events[0]["owner"] == "scanner"
    assert events[0]["source"] == "auto"
    print("  ✅ Scanner 认领事件已记录: source=auto")

    # ----- Step 4: Fixer 等待 + 自治认领 -----
    print(f"\n[Step 4] Fixer 启动: 扫描 #{t1['id']} 完成后, 自动认领 #{t2['id']}")
    success = scenario.fixer_run(fixer, t2["id"], subagent_runner)
    assert success, "Fixer 应该认领到任务"

    # 验证 2: claim_events 现在有 2 条
    events = scenario.claim_log.read_all()
    assert len(events) == 2
    assert events[1]["owner"] == "fixer"
    print(f"  ✅ Fixer 认领事件: total_events={len(events)}")

    # ----- Step 5: Lead 汇总 -----
    print(f"\n[Step 5] Lead drain 邮箱, 汇总报告")
    reports = scenario.lead_collect_reports()
    assert len(reports) == 2
    senders = [r["from"] for r in reports]
    assert "scanner" in senders
    assert "fixer" in senders
    print(f"  ✅ Lead 收到 {len(reports)} 份报告, 来自 {senders}")

    # ----- Step 6: 验证任务图状态 -----
    print(f"\n[Step 6] 验证任务图最终状态")
    final_tasks = scenario.task_mgr.list()
    completed = [t for t in final_tasks if t["status"] == "completed"]
    assert len(completed) == 2
    print(f"  ✅ 所有任务完成: {[t['id'] for t in completed]}")

    # ----- Step 7: 验证子上下文隔离 -----
    print(f"\n[Step 7] 验证 subagent 上下文隔离")
    # scanner 和 fixer 的 messages 应该不同 (各自有独立的对话历史)
    assert scanner.messages != fixer.messages
    # 验证 scanner 的 messages 包含"扫描任务"的 prompt
    scanner_texts = []
    for m in scanner.messages:
        c = m.get("content", "")
        if isinstance(c, str):
            scanner_texts.append(c)
    scanner_blob = " ".join(scanner_texts)
    assert "扫描任务" in scanner_blob
    # 验证 fixer 的 messages 包含"修复 task"的 prompt
    fixer_texts = []
    for m in fixer.messages:
        c = m.get("content", "")
        if isinstance(c, str):
            fixer_texts.append(c)
    fixer_blob = " ".join(fixer_texts)
    assert "修复 task" in fixer_blob
    # 验证两者不互相污染
    assert "修复 task" not in scanner_blob
    assert "扫描任务" not in fixer_blob
    print("  ✅ Scanner/Fixer messages 独立 (上下文隔离, 无串扰)")

    # ----- Step 8: 验证全链路可追溯 -----
    print(f"\n[Step 8] 验证协作链可追溯")
    print(scenario.render_trace())
    trace_actions = [a for _, a, _ in scenario.trace]
    assert "task_create" in trace_actions
    assert "spawn_teammate" in trace_actions
    assert "claim_task" in trace_actions
    assert "delegate_subagent" in trace_actions
    assert "report_to_lead" in trace_actions
    assert "collect_reports" in trace_actions
    print(f"  ✅ 协作链完整: {len(scenario.trace)} 步, 涵盖 6 类动作")

    # ----- 清理 -----
    # shutil.rmtree(scenario.test_dir)
    print()
    print("=" * 70)
    print("✅ 全流程协作测试通过")
    print("=" * 70)


def test_claim_race():
    """并发认领测试: 验证 ClaimLock 原子性."""
    print("\n" + "=" * 70)
    print("测试: 两个 teammate 同时尝试认领同一任务")
    print("=" * 70)

    test_dir = "test_claim_race_dir"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)

    tm = TaskManager(tasks_dir=test_dir)
    log = ClaimEventLog(log_path=f"{test_dir}/claim_events.jsonl")
    lock = ClaimLock()

    # 创建任务
    t = tm.create("竞争任务", claim_role="scanner")
    print(f"\n创建任务 #{t['id']}")

    # 两个线程同时尝试认领
    results = []
    def try_claim(name):
        with lock:
            task = tm.get(t["id"])
            if task.get("owner"):
                results.append((name, "rejected", task["owner"]))
                return
            time.sleep(0.01)  # 模拟处理时间
            tm.update(t["id"], owner=name, status="in_progress",
                      claimed_at=time.time(), claim_source="manual")
            log.log_claim(t["id"], name, "scanner", source="manual")
            results.append((name, "success", name))

    threads = [threading.Thread(target=try_claim, args=(n,))
               for n in ["scanner", "fixer"]]
    for t_ in threads:
        t_.start()
    for t_ in threads:
        t_.join()

    # 验证: 只有 1 个成功
    success = [r for r in results if r[1] == "success"]
    rejected = [r for r in results if r[1] == "rejected"]
    assert len(success) == 1
    assert len(rejected) == 1
    print(f"  ✅ 竞争结果: 1 成功 ({success[0][0]}), 1 拒绝 ({rejected[0][0]})")

    # 验证: 最终任务只有 1 个 owner
    final = tm.get(t["id"])
    assert final["owner"] in ["scanner", "fixer"]
    assert final["claim_source"] == "manual"
    print(f"  ✅ 最终 owner={final['owner']}, 无重复")

    # 验证: 事件日志只有 1 条
    events = log.read_all()
    assert len(events) == 1
    print(f"  ✅ Claim Event Log: {len(events)} 条 (无重复事件)")

    # shutil.rmtree(test_dir)
    print()


if __name__ == "__main__":
    test_full_collaboration()
    test_claim_race()
    print("=" * 70)
    print("🎉 全部协作测试通过")
    print("=" * 70)
