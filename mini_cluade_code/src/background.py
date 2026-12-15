"""
s13: Background Tasks - 后台任务
把慢命令移到后台执行，主循环继续推进别的事情。

核心设计:
  - RuntimeTaskRecord: {id, command, status, started_at, result_preview, output_file}
  - 一任务一 JSON + 一 LOG 文件，存到 .runtime-tasks/ 目录
  - 完成后写通知到队列，下一轮主循环前 drain 通知
  - 通知只放摘要，完整输出写文件
"""
import json
import subprocess
import threading
import time
import uuid
from pathlib import Path


class BackgroundManager:
    """后台任务管理器。

    特点:
    - 慢命令在后台线程执行，主循环立刻拿到 task_id
    - 完成后写通知到队列，下一轮主循环前统一 drain
    - 完整输出写磁盘，通知只放摘要
    """

    def __init__(self, runtime_dir: str = ".runtime-tasks"):
        self.runtime_dir = Path(runtime_dir)
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.tasks = {}
        self.notifications = []
        self.lock = threading.Lock()

    def _task_json_path(self, task_id: str) -> Path:
        return self.runtime_dir / f"{task_id}.json"

    def _task_log_path(self, task_id: str) -> Path:
        return self.runtime_dir / f"{task_id}.log"

    def _save_task(self, task: dict):
        with open(self._task_json_path(task["id"]), "w", encoding="utf-8") as f:
            json.dump(task, f, indent=2, ensure_ascii=False)

    def _load_task(self, task_id: str) -> dict:
        path = self._task_json_path(task_id)
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def run(self, command: str, cwd: str = None) -> str:
        """启动后台任务，立刻返回 task_id。"""
        task_id = uuid.uuid4().hex[:8]
        task = {
            "id": task_id,
            "command": command,
            "status": "running",
            "started_at": time.time(),
            "result_preview": "",
            "output_file": "",
            "cwd": cwd or "",
        }

        with self.lock:
            self.tasks[task_id] = task
            self._save_task(task)

        thread = threading.Thread(
            target=self._execute,
            args=(task_id, command, cwd),
            daemon=True,
        )
        thread.start()

        return task_id

    def _execute(self, task_id: str, command: str, cwd: str = None):
        """后台执行线: 执行命令，完成后写通知。"""
        log_path = self._task_log_path(task_id)
        preview = ""

        try:
            result = subprocess.run(
                command, shell=True, capture_output=True,
                text=True, timeout=300, cwd=cwd
            )
            output = result.stdout + result.stderr
            status = "completed" if result.returncode == 0 else "failed"
            preview = output[:500]
        except subprocess.TimeoutExpired:
            output = ""
            status = "timeout"
            preview = "command timed out (300s)"

        # 完整输出写文件
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(output)

        # 更新任务状态
        with self.lock:
            task = self.tasks.get(task_id)
            if task:
                task["status"] = status
                task["result_preview"] = preview
                task["output_file"] = str(log_path)
                task["finished_at"] = time.time()
                self._save_task(task)

            # 写通知
            self.notifications.append({
                "type": "background_completed",
                "task_id": task_id,
                "status": status,
                "preview": preview,
            })

    def check(self, task_id: str) -> dict:
        """查看后台任务状态。"""
        # 先从内存查
        task = self.tasks.get(task_id)
        if task:
            return task
        # 再从磁盘查
        return self._load_task(task_id)

    def drain_notifications(self) -> list:
        """排空通知队列。"""
        with self.lock:
            notifications = self.notifications[:]
            self.notifications.clear()
        return notifications

    def render(self) -> str:
        """渲染所有后台任务状态。"""
        tasks = list(self.tasks.values())
        if not tasks:
            return "（没有后台任务）"

        lines = []
        for t in tasks:
            icon = {
                "running": "[~]",
                "completed": "[x]",
                "failed": "[!]",
                "timeout": "[T]",
            }.get(t["status"], "[?]")

            elapsed = ""
            if t["status"] == "running":
                elapsed = f" ({time.time() - t['started_at']:.0f}s)"

            lines.append(f"{icon} {t['id']}: {t['command']}{elapsed}")
        return "\n".join(lines)


# 工具 schemas
BACKGROUND_TOOLS = [
    {
        "name": "background_run",
        "description": "在后台线程执行一条 shell 命令，立即返回 8 位 task_id，不阻塞主循环（300 秒超时；完成后自动发通知，完整输出写入日志文件）。用于耗时较长、不需要立即拿结果的命令，如构建、批量处理。不要用于 30 秒内能结束且需要马上看输出的短命令（用 run_shell）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "cmd": {"type": "string", "description": "要在后台执行的 shell 命令；最长运行 300 秒"}
            },
            "required": ["cmd"]
        }
    },
    {
        "name": "background_check",
        "description": "查看一个后台任务的状态和结果摘要（status 为 running/completed/failed/timeout，含输出前 500 字符预览和完整日志文件路径）。用于 background_run 之后想确认进度或拿结果时。不要用于启动新任务（用 background_run），也不要用于任务板上的持久任务（用 task_get）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "后台任务 ID（8 位字符串，来自 background_run 的返回）"}
            },
            "required": ["task_id"]
        }
    },
]
