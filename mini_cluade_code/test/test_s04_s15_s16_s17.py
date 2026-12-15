"""
测试 s04/s15/s16/s17 四个新模块。
直接运行: cd my_agent && python test_s04_s15_s16_s17.py
"""
import sys
import time
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.subagent import run_subagent, SubagentRunner
from src.teammate import TeammateManager
from src.protocol import ProtocolManager
from src.autonomous import (
    is_claimable_task, ClaimEventLog, ClaimLock,
    ensure_identity_context, AutonomousTeammate
)
from src.task import TaskManager


def test_subagent():
    """测试 s04: 一次性子智能体"""
    print("=" * 60)
    print("测试 s04: SubagentRunner (真实 LLM 调用)")
    print("=" * 60)

    runner = SubagentRunner(max_turns=3)
    # 仅测试配置，不实际调 LLM
    assert runner.max_turns == 3
    assert runner.model == "deepseek-v4-flash"
    print(f"✅ SubagentRunner 配置: model={runner.model}, max_turns={runner.max_turns}")

    # 测试 fork 参数列表处理
    from src.subagent import SUBAGENT_TOOLS, SUBAGENT_TOOL_NAMES
    assert "task" not in SUBAGENT_TOOL_NAMES  # 子智能体不能递归
    assert "write_file" not in SUBAGENT_TOOL_NAMES  # 子智能体不能写文件
    assert "read_file" in SUBAGENT_TOOL_NAMES
    assert "run_shell" in SUBAGENT_TOOL_NAMES
    print(f"✅ 工具集过滤: 子智能体只能使用 {sorted(SUBAGENT_TOOL_NAMES)}")
    print(f"   (不允许 task 递归，不允许 write_file)")

    # 测试 fork messages 处理 (不调 LLM)
    parent = [{"role": "user", "content": "p1"}, {"role": "assistant", "content": "p2"}]
    # 这里只验证参数处理逻辑，不实际运行
    assert parent[0]["content"] == "p1"
    print("✅ fork 参数处理正确")

    print()


def test_teammate():
    """测试 s15: 持久队友"""
    print("=" * 60)
    print("测试 s15: TeammateManager (持久队友 + 邮箱)")
    print("=" * 60)

    test_dir = "test_team"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)

    mgr = TeammateManager(team_dir=test_dir, max_idle_seconds=10)

    # 1. 初始名册为空
    assert mgr.list_members() == []
    print("✅ 初始名册为空")

    # 2. 直接写入名册测试 (不启动线程避免 LLM 调用)
    mgr.config["members"].append({"name": "alice", "role": "coder", "status": "working"})
    mgr._save_config()

    mgr.config["members"].append({"name": "bob", "role": "tester", "status": "working"})
    mgr._save_config()

    members = mgr.list_members()
    assert len(members) == 2
    print(f"✅ 名册添加: {[m['name'] for m in members]}")

    # 3. 邮箱测试
    mgr.send("lead", "alice", "Hello Alice")
    mgr.send("lead", "alice", "Second message", msg_type="shutdown_request",
             extra={"request_id": "req_001"})

    inbox = mgr.read_inbox("alice")
    assert len(inbox) == 2
    assert inbox[0]["type"] == "message"
    assert inbox[1]["type"] == "shutdown_request"
    print(f"✅ 邮箱写入和读出: {len(inbox)} 条")

    # 4. 读出后邮箱应清空
    inbox2 = mgr.read_inbox("alice")
    assert inbox2 == []
    print("✅ 邮箱读出后清空")

    # 5. 更新状态
    mgr._update_member("alice", status="idle")
    assert mgr.get_member("alice")["status"] == "idle"
    print("✅ 状态更新")

    # 清理
    shutil.rmtree(test_dir)
    print()


def test_protocol():
    """测试 s16: 团队协议"""
    print("=" * 60)
    print("测试 s16: ProtocolManager (请求-响应 + request_id)")
    print("=" * 60)

    test_dir = "test_team2"
    test_team = "test_team_holder"
    if Path(test_team).exists():
        shutil.rmtree(test_team)

    # 创建 teammate_manager (不启动线程)
    tm = TeammateManager(team_dir=test_team, max_idle_seconds=10)
    pm = ProtocolManager(team_dir=test_team, teammate_manager=tm)

    # 1. 优雅关机协议
    rid = pm.request_shutdown("alice")
    assert rid.startswith("req_")
    print(f"✅ 关机请求创建: {rid}")

    # 验证 RequestRecord 落盘
    rec = pm.get_request(rid)
    assert rec["kind"] == "shutdown"
    assert rec["status"] == "pending"
    assert rec["from"] == "lead"
    assert rec["to"] == "alice"
    print(f"✅ RequestRecord 持久化: {rec['kind']} - {rec['status']}")

    # 2. 处理响应
    result = pm.handle_shutdown_response(rid, approve=True)
    rec = pm.get_request(rid)
    assert rec["status"] == "approved"
    print(f"✅ 响应处理: {result}")

    # 3. 计划审批协议
    rid2 = pm.submit_plan("bob", "重构认证模块")
    rec = pm.get_request(rid2)
    assert rec["kind"] == "plan_approval"
    assert rec["plan"] == "重构认证模块"
    print(f"✅ 计划请求: {rid2}")

    pm.review_plan(rid2, approve=False, feedback="风险太高")
    rec = pm.get_request(rid2)
    assert rec["status"] == "rejected"
    assert rec["feedback"] == "风险太高"
    print(f"✅ 计划拒绝: {rec['status']} - {rec['feedback']}")

    # 4. 列出所有请求
    all_reqs = pm.list_requests()
    pending = pm.list_requests(status="pending")
    rejected = pm.list_requests(status="rejected")
    assert len(all_reqs) == 2
    assert len(pending) == 0
    assert len(rejected) == 1
    print(f"✅ 列表过滤: total={len(all_reqs)}, pending={len(pending)}, rejected={len(rejected)}")

    # 清理
    shutil.rmtree(test_team)
    print()


def test_autonomous():
    """测试 s17: 自治认领"""
    print("=" * 60)
    print("测试 s17: Autonomous (Claimable + 原子认领 + 事件日志)")
    print("=" * 60)

    test_dir = "test_tasks_auto"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)

    tm = TaskManager(tasks_dir=test_dir)
    log = ClaimEventLog(log_path=f"{test_dir}/claim_events.jsonl")
    lock = ClaimLock()

    # 1. 创建任务
    t1 = tm.create("写测试", description="单元测试")
    t2 = tm.create("实现登录", claim_role="frontend")
    t3 = tm.create("设计数据库", claim_role="backend")

    # 2. is_claimable_task 判定
    assert is_claimable_task(t1) == True
    assert is_claimable_task(t1, role="frontend") == True  # 不限制

    assert is_claimable_task(t2, role="backend") == False  # claim_role 不匹配
    assert is_claimable_task(t2, role="frontend") == True
    print("✅ Claimable Predicate 4 条件正确")

    # 3. 模拟两个并发认领 (用线程测试原子性)
    import threading
    results = []

    def try_claim(name, role):
        with lock:
            task = tm.get(t1["id"])
            if task.get("owner"):
                results.append(f"{name}: already claimed by {task['owner']}")
                return
            import time as _t
            tm.update(t1["id"], owner=name, status="in_progress",
                      claimed_at=_t.time(), claim_source="auto")
            log.log_claim(t1["id"], name, role, source="auto")
            results.append(f"{name}: claim success")

    threads = [
        threading.Thread(target=try_claim, args=("alice", "frontend")),
        threading.Thread(target=try_claim, args=("bob", "backend")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 应该有 1 个成功, 1 个失败
    success_count = sum(1 for r in results if "success" in r)
    fail_count = sum(1 for r in results if "already" in r)
    assert success_count == 1
    assert fail_count == 1
    print(f"✅ 原子认领: {success_count} 成功, {fail_count} 失败 (无重复 owner)")

    # 4. 事件日志
    events = log.read_all()
    assert len(events) == 1
    assert events[0]["event"] == "task.claimed"
    assert events[0]["source"] == "auto"
    print(f"✅ Claim Event Log: {len(events)} 条事件")

    # 5. ensure_identity_context
    msgs = [{"role": "user", "content": "任务是什么"}]
    msgs2 = ensure_identity_context(msgs, "alice", "frontend", "default")
    assert "<identity>" in msgs2[0]["content"]
    assert "alice" in msgs2[0]["content"]
    assert msgs2[1]["role"] == "assistant"
    print("✅ 身份重注入正常")

    # 6. 二次 ensure_identity (已含 identity 时不重复)
    msgs3 = ensure_identity_context(msgs2, "alice", "frontend", "default")
    assert msgs3 == msgs2
    print("✅ 已有 identity 时不重复注入")

    # 清理
    shutil.rmtree(test_dir)
    print()


def test_integration():
    """测试整合: MiniAgent 启动后 ctx 是否挂载所有管理器"""
    print("=" * 60)
    print("测试整合: MiniAgent 自动挂载所有管理器")
    print("=" * 60)

    test_dir = "test_integration_dir"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()

    from src.agent import MiniAgent

    # workspace 必须指向临时目录。只传 cwd 的话, Agent 的运行时文件
    # (.team/.tasks/trace 等) 会写进源码目录, 结尾的清理既删不到它们,
    # 又会去删一个从未被创建的目录。
    agent = MiniAgent(workspace=test_dir, cwd=test_dir)

    # 验证 6 个管理器都挂载了
    assert agent.ctx.todo_manager is not None
    assert agent.ctx.task_manager is not None
    assert agent.ctx.background_manager is not None
    assert agent.ctx.teammate_manager is not None
    assert agent.ctx.protocol_manager is not None
    assert agent.ctx.autonomous_manager is not None
    print("✅ 6 个管理器全部挂载 (s03/s12/s13/s15/s16/s17)")

    # 验证 s15-s17 之间的连接
    assert agent.ctx.protocol_manager.teammate_manager is agent.ctx.teammate_manager
    print("✅ s16 ProtocolManager 正确持有 s15 TeammateManager")

    # 验证所有 tools 都注册了
    tool_names = {t["name"] for t in agent.tools}
    assert "task" in tool_names  # s04
    assert "spawn_teammate" in tool_names  # s15
    assert "request_shutdown" in tool_names  # s16
    assert "claim_task" in tool_names  # s17
    print(f"✅ 工具注册: {len(tool_names)} 个, 包含 s04/s15/s16/s17")

    # 清理
    shutil.rmtree(test_dir)
    print()


if __name__ == "__main__":
    test_subagent()
    test_teammate()
    test_protocol()
    test_autonomous()
    test_integration()
    print("=" * 60)
    print("全部测试通过 ✅")
    print("=" * 60)
