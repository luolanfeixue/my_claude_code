"""
协作测试持久化文件查看器：
  - 不调用 LLM
  - 直接用 write_artifact() 写出协作测试中各组件会持久化的所有文件
  - 用 cat/find 风格的 stdout 列出 + 打印每个文件内容
"""
import sys
import json
import time
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_agent.teammate import TeammateManager
from mini_agent.task import TaskManager
from mini_agent.protocol import ProtocolManager
from mini_agent.autonomous import ClaimEventLog


ROOT = Path("show_artifacts_dir")


def reset():
    if ROOT.exists():
        shutil.rmtree(ROOT)
    ROOT.mkdir(parents=True)


def make_files():
    """手工写入测试中各阶段会产生的持久化文件。"""
    # ---------- 1. .team/config.json (s15 名册) ----------
    team = TeammateManager(team_dir=str(ROOT / ".team"))
    team.config["members"].extend([
        {"name": "scanner", "role": "scanner", "status": "working"},
        {"name": "fixer",   "role": "fixer",   "status": "working"},
    ])
    team._save_config()

    # ---------- 2. .team/inbox/*.jsonl (s15 邮箱) ----------
    # lead 的 inbox 收到 scanner/fixer 的报告
    inbox_dir = ROOT / ".team" / "inbox"
    inbox_dir.mkdir(exist_ok=True)
    with open(inbox_dir / "lead.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({
            "type": "report", "from": "scanner", "to": "lead",
            "content": "task #1 完成: 确认 #TS001 是真阳性: SQL 注入, 出现在 line 42",
            "timestamp": time.time(),
            "task_id": 1, "summary": "scanner_triage",
        }, ensure_ascii=False) + "\n")
        f.write(json.dumps({
            "type": "report", "from": "fixer", "to": "lead",
            "content": "task #2 修复完成: 已修复 SQL 注入, 添加参数化查询",
            "timestamp": time.time(),
            "task_id": 2, "patch": "fixer_patch",
        }, ensure_ascii=False) + "\n")

    # ---------- 3. .tasks/task_*.json (s12 任务图) ----------
    tasks_dir = ROOT / ".tasks"
    tasks_dir.mkdir(exist_ok=True)
    task1 = {
        "id": 1, "subject": "扫描代码库安全漏洞",
        "description": "SCA + SAST 全量扫描",
        "status": "completed",
        "blockedBy": [], "blocks": [2], "owner": "scanner",
        "claim_role": "scanner", "required_role": "",
        "claimed_at": time.time(), "claim_source": "auto",
    }
    task2 = {
        "id": 2, "subject": "修复高危漏洞",
        "description": "基于扫描结果生成补丁",
        "status": "completed",
        "blockedBy": [1], "blocks": [], "owner": "fixer",
        "claim_role": "fixer", "required_role": "",
        "claimed_at": time.time(), "claim_source": "auto",
    }
    with open(tasks_dir / "task_1.json", "w", encoding="utf-8") as f:
        json.dump(task1, f, indent=2, ensure_ascii=False)
    with open(tasks_dir / "task_2.json", "w", encoding="utf-8") as f:
        json.dump(task2, f, indent=2, ensure_ascii=False)

    # ---------- 4. .tasks/claim_events.jsonl (s17 事件日志) ----------
    log_path = tasks_dir / "claim_events.jsonl"
    with open(log_path, "w", encoding="utf-8") as f:
        f.write(json.dumps({
            "event": "task.claimed", "task_id": 1, "owner": "scanner",
            "role": "scanner", "source": "auto", "ts": time.time(),
        }, ensure_ascii=False) + "\n")
        f.write(json.dumps({
            "event": "task.claimed", "task_id": 2, "owner": "fixer",
            "role": "fixer", "source": "auto", "ts": time.time(),
        }, ensure_ascii=False) + "\n")


def render_tree():
    """像 find / tree 一样列出所有持久化文件。"""
    print("=" * 70)
    print("协作测试期间会产生的持久化文件结构")
    print("=" * 70)
    print(f"  {ROOT}/")

    def walk(p, prefix=""):
        items = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name))
        for i, item in enumerate(items):
            is_last = i == len(items) - 1
            connector = "└── " if is_last else "├── "
            print(f"{prefix}{connector}{item.name}")
            if item.is_dir():
                extension = "    " if is_last else "│   "
                walk(item, prefix + extension)

    walk(ROOT)
    print()


def render_file(path: Path, max_lines=None):
    print(f"-" * 70)
    print(f"📄 {path}")
    print(f"-" * 70)
    if not path.exists():
        print("  (file not found)")
        return

    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if max_lines and len(lines) > max_lines:
        for line in lines[:max_lines]:
            print(f"  {line}")
        print(f"  ... (truncated, total {len(lines)} lines)")
    else:
        for line in lines:
            print(f"  {line}")
    print()


if __name__ == "__main__":
    reset()
    make_files()

    render_tree()

    print("=" * 70)
    print("每个持久化文件的内容")
    print("=" * 70)
    render_file(ROOT / ".team" / "config.json")
    render_file(ROOT / ".team" / "inbox" / "lead.jsonl")
    render_file(ROOT / ".tasks" / "task_1.json")
    render_file(ROOT / ".tasks" / "task_2.json")
    render_file(ROOT / ".tasks" / "claim_events.jsonl")

    # 清理
    # shutil.rmtree(ROOT)
    print("=" * 70)
    print("✅ 演示完成, 临时目录已清理")
    print("=" * 70)
