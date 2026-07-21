"""
s15 + s16 持久化文件查看器:
  - .team/config.json              s15 队伍名册
  - .team/inbox/<name>.jsonl       s15 每个队友的邮箱 (alice.jsonl, bob.jsonl, lead.jsonl)
  - .team/requests/<id>.json       s16 每个 RequestRecord 持久化

直接运行: python3 show_s15_s16_artifacts.py
"""
import sys
import json
import time
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_agent.teammate import TeammateManager, Teammate
from mini_agent.protocol import ProtocolManager


ROOT = Path("show_s15_s16_dir")


def reset():
    if ROOT.exists():
        shutil.rmtree(ROOT)
    ROOT.mkdir(parents=True)


def make_files():
    """手工构造 s15 + s16 会产生的所有持久化文件."""
    # ---- s15: 队伍名册 + 邮箱 ----
    team = TeammateManager(team_dir=str(ROOT / ".team"))
    team.config["members"].extend([
        {"name": "alice", "role": "coder",   "status": "working"},
        {"name": "bob",   "role": "tester",  "status": "working"},
        {"name": "lead",  "role": "lead",    "status": "working"},
    ])
    team._save_config()

    # ---- s15: 每个队友的邮箱 (一队友一文件) ----
    inbox_dir = ROOT / ".team" / "inbox"
    inbox_dir.mkdir(exist_ok=True)

    # alice 收到 lead 的分派
    with open(inbox_dir / "alice.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({
            "type": "message", "from": "lead", "to": "alice",
            "content": "请实现登录功能",
            "timestamp": time.time(),
        }, ensure_ascii=False) + "\n")

    # bob 收到 lead 的分派
    with open(inbox_dir / "bob.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({
            "type": "message", "from": "lead", "to": "bob",
            "content": "请为登录功能写测试",
            "timestamp": time.time(),
        }, ensure_ascii=False) + "\n")

    # lead 收到 alice/bob 的回传
    with open(inbox_dir / "lead.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({
            "type": "message", "from": "alice", "to": "lead",
            "content": "登录功能已实现, PR #42",
            "timestamp": time.time(),
        }, ensure_ascii=False) + "\n")
        f.write(json.dumps({
            "type": "message", "from": "bob", "to": "lead",
            "content": "测试已通过, 覆盖率 95%",
            "timestamp": time.time(),
        }, ensure_ascii=False) + "\n")

    # ---- s16: 持久化 RequestRecord (一请求一文件) ----
    pm = ProtocolManager(team_dir=str(ROOT / ".team"), teammate_manager=team)
    # 协议 1: 优雅关机
    rid1 = pm.request_shutdown("alice")
    pm.handle_shutdown_response(rid1, approve=True)
    # 协议 2: 计划审批
    rid2 = pm.submit_plan("bob", "重构认证模块, 拆为 3 个 PR")
    pm.review_plan(rid2, approve=False, feedback="风险太高, 先出 RFC")

    # 增加一个 pending 状态的请求, 用于展示
    rid3 = pm.request_shutdown("bob")  # 仍 pending


def render_tree():
    print("=" * 70)
    print("s15 + s16 持久化文件结构")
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


def render_file(path: Path, label=""):
    print("-" * 70)
    print(f"📄 {label or path.name}: {path.relative_to(ROOT.parent)}")
    print("-" * 70)
    if not path.exists():
        print("  (not found)")
        return

    text = path.read_text(encoding="utf-8")
    for line in text.splitlines():
        print(f"  {line}")
    print()


if __name__ == "__main__":
    reset()
    make_files()

    render_tree()

    print("=" * 70)
    print("s15 名册 + 邮箱 内容")
    print("=" * 70)
    render_file(ROOT / ".team" / "config.json", "s15 队伍名册")
    render_file(ROOT / ".team" / "inbox" / "alice.jsonl", "s15 alice 邮箱")
    render_file(ROOT / ".team" / "inbox" / "bob.jsonl",   "s15 bob 邮箱")
    render_file(ROOT / ".team" / "inbox" / "lead.jsonl",  "s15 lead 邮箱")

    print("=" * 70)
    print("s16 协议请求 内容")
    print("=" * 70)
    requests_dir = ROOT / ".team" / "requests"
    for p in sorted(requests_dir.glob("req_*.json")):
        render_file(p, "s16 RequestRecord")

    # shutil.rmtree(ROOT)
    print("=" * 70)
    print("✅ 演示完成, 临时目录已清理")
    print("=" * 70)
