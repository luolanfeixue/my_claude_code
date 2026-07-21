"""
测试 s03/s12/s13 三个新模块的功能。
直接运行: cd my_agent && python test_s03_s12_s13.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_agent.todo import TodoManager
from mini_agent.task import TaskManager
from mini_agent.background import BackgroundManager


def test_todo():
    """测试 s03: TodoManager"""
    print("=" * 60)
    print("测试 s03: TodoManager (会话内计划)")
    print("=" * 60)

    mgr = TodoManager()

    # 创建计划
    result = mgr.update([
        {"content": "读文件", "status": "in_progress", "activeForm": "正在读文件"},
        {"content": "写代码", "status": "pending"},
        {"content": "跑测试", "status": "pending"},
    ])
    print(f"\n创建计划:\n{result}")

    # 验证渲染
    assert "[>] 读文件" in result
    assert "[ ] 写代码" in result
    assert "[ ] 跑测试" in result
    print("✅ 计划创建和渲染正确")

    # 测试单 in_progress 约束
    try:
        mgr.update([
            {"content": "任务A", "status": "in_progress"},
            {"content": "任务B", "status": "in_progress"},
        ])
        assert False, "应该抛出异常"
    except ValueError as e:
        print(f"✅ 单 in_progress 约束生效: {e}")

    # 测试失活提醒
    for i in range(4):
        mgr.tick()
    assert mgr.should_remind()
    print(f"✅ 失活提醒生效 (rounds_since_update={mgr.rounds_since_update})")

    print()


def test_task():
    """测试 s12: TaskManager"""
    print("=" * 60)
    print("测试 s12: TaskManager (持久化任务图)")
    print("=" * 60)

    mgr = TaskManager(tasks_dir="test_tasks")

    # 创建任务
    t1 = mgr.create("写解析器", description="实现语法解析")
    t2 = mgr.create("写语义检查", description="实现类型检查")
    t3 = mgr.create("写测试", description="编写单元测试")
    t4 = mgr.create("整体验收", description="最终验收")

    print(f"\n创建了 4 个任务:")
    print(f"  #{t1['id']} {t1['subject']}")
    print(f"  #{t2['id']} {t2['subject']}")
    print(f"  #{t3['id']} {t3['subject']}")
    print(f"  #{t4['id']} {t4['subject']}")

    # 添加依赖: t1 -> t2, t1 -> t3, t2+t3 -> t4
    mgr.add_dependency(t1["id"], t2["id"])
    mgr.add_dependency(t1["id"], t3["id"])
    mgr.add_dependency(t2["id"], t4["id"])
    mgr.add_dependency(t3["id"], t4["id"])

    print(f"\n添加依赖: #{t1['id']} -> #{t2['id']}, #{t1['id']} -> #{t3['id']}, #{t2['id']}+#{t3['id']} -> #{t4['id']}")

    # 验证依赖
    t2_loaded = mgr.get(t2["id"])
    assert t1["id"] in t2_loaded["blockedBy"]
    print(f"✅ 依赖关系正确: #{t2['id']} blockedBy {t2_loaded['blockedBy']}")

    # 验证 ready 列表
    ready = mgr.ready_list()
    ready_ids = [t["id"] for t in ready]
    assert t1["id"] in ready_ids
    assert t2["id"] not in ready_ids  # 被 t1 阻塞
    assert t4["id"] not in ready_ids  # 被 t2 和 t3 阻塞
    print(f"✅ Ready 列表正确: {ready_ids}")

    # 完成 t1，解锁 t2 和 t3
    mgr.complete(t1["id"])
    ready = mgr.ready_list()
    ready_ids = [t["id"] for t in ready]
    assert t2["id"] in ready_ids
    assert t3["id"] in ready_ids
    assert t4["id"] not in ready_ids
    print(f"✅ 完成 #{t1['id']} 后自动解锁: {ready_ids}")

    # 完成 t2 和 t3，解锁 t4
    mgr.complete(t2["id"])
    mgr.complete(t3["id"])
    ready = mgr.ready_list()
    ready_ids = [t["id"] for t in ready]
    assert t4["id"] in ready_ids
    print(f"✅ 完成 #{t2['id']} 和 #{t3['id']} 后解锁 #{t4['id']}")

    # 渲染任务板
    print(f"\n任务板:\n{mgr.render()}")

    # 清理
    import shutil
    shutil.rmtree("test_tasks")
    print("✅ 任务文件已持久化并清理\n")


def test_background():
    """测试 s13: BackgroundManager"""
    print("=" * 60)
    print("测试 s13: BackgroundManager (后台任务)")
    print("=" * 60)

    mgr = BackgroundManager(runtime_dir="test_runtime")

    # 启动后台任务
    task_id = mgr.run("echo 'hello background'")
    print(f"\n启动后台任务: {task_id}")

    # 立刻返回，不阻塞
    assert task_id in mgr.tasks
    print(f"✅ 立即返回 task_id，不阻塞主循环")

    # 等待完成
    time.sleep(1)

    # 检查状态
    task = mgr.check(task_id)
    assert task["status"] == "completed"
    assert "hello background" in task["result_preview"]
    print(f"✅ 任务完成: status={task['status']}")
    print(f"  preview: {task['result_preview']}")

    # 检查通知
    notifications = mgr.drain_notifications()
    assert len(notifications) == 1
    assert notifications[0]["task_id"] == task_id
    assert notifications[0]["status"] == "completed"
    print(f"✅ 通知队列正确: {len(notifications)} 条通知")

    # 检查输出文件
    log_path = mgr._task_log_path(task_id)
    assert log_path.exists()
    content = log_path.read_text()
    assert "hello background" in content
    print(f"✅ 完整输出已写入文件: {log_path}")

    # 渲染
    print(f"\n后台任务列表:\n{mgr.render()}")

    # 清理
    import shutil
    shutil.rmtree("test_runtime")
    print("✅ 后台任务文件已清理\n")


def test_background_slow():
    """测试慢命令不阻塞"""
    print("=" * 60)
    print("测试 s13: 慢命令不阻塞主循环")
    print("=" * 60)

    mgr = BackgroundManager(runtime_dir="test_runtime2")

    start = time.time()
    task_id = mgr.run("sleep 2 && echo 'done'")
    elapsed = time.time() - start

    print(f"\n启动 'sleep 2' 命令:")
    print(f"  返回耗时: {elapsed:.3f}s")
    assert elapsed < 0.5, f"应该立即返回，实际耗时 {elapsed:.3f}s"
    print("✅ 慢命令立即返回，不阻塞")

    # 等待完成
    time.sleep(3)
    task = mgr.check(task_id)
    assert task["status"] == "completed"
    print(f"✅ 后台任务最终完成: {task['result_preview']}")

    notifications = mgr.drain_notifications()
    assert len(notifications) == 1
    print(f"✅ 通知已送达\n")

    import shutil
    shutil.rmtree("test_runtime2")


if __name__ == "__main__":
    test_todo()
    test_task()
    test_background()
    test_background_slow()
    print("=" * 60)
    print("全部测试通过 ✅")
    print("=" * 60)
