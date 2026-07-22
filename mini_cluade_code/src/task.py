"""
s12: Task System - 持久化任务图
把"会话里的 todo"升级成"可持久化的任务图"。

核心设计:
  - TaskRecord: {id, subject, description, status, blockedBy, blocks, owner}
  - 依赖关系双向维护: blockedBy + blocks
  - complete() 自动解锁后续任务
  - is_ready() 判断谁可以开工
  - 一任务一文件持久化到 .tasks/ 目录
"""
import json
import os
from pathlib import Path


class TaskManager:
    """持久化任务管理器。

    特点:
    - 一任务一 JSON 文件，存到 .tasks/ 目录
    - 依赖关系双向维护
    - complete() 自动解锁后续任务
    """

    def __init__(self, tasks_dir: str = ".tasks"):
        self.tasks_dir = Path(tasks_dir)
        self.tasks_dir.mkdir(parents=True, exist_ok=True)

    def _task_path(self, task_id: int) -> Path:
        return self.tasks_dir / f"task_{task_id}.json"

    def _save(self, task: dict):
        with open(self._task_path(task["id"]), "w", encoding="utf-8") as f:
            json.dump(task, f, indent=2, ensure_ascii=False)

    def _load(self, task_id: int) -> dict:
        path = self._task_path(task_id)
        if not path.exists():
            raise ValueError(f"任务不存在: {task_id}")
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _all_tasks(self) -> list:
        tasks = []
        for p in sorted(self.tasks_dir.glob("task_*.json")):
            with open(p, "r", encoding="utf-8") as f:
                tasks.append(json.load(f))
        return tasks

    def _next_id(self) -> int:
        existing = [t["id"] for t in self._all_tasks()]
        return max(existing, default=0) + 1

    def create(self, subject: str, description: str = "", owner: str = "",
               claim_role: str = "", required_role: str = "") -> dict:
        """创建新任务。

        s17 扩展:
          - claim_role: 认领角色限制 (e.g. "frontend")
          - required_role: 必需角色 (e.g. "backend")
        """
        task = {
            "id": self._next_id(),
            "subject": subject,
            "description": description,
            "status": "pending",
            "blockedBy": [],
            "blocks": [],
            "owner": owner,
            "claim_role": claim_role,
            "required_role": required_role,
        }
        self._save(task)
        return task

    def get(self, task_id: int) -> dict:
        """获取单个任务。"""
        return self._load(task_id)

    def list(self) -> list:
        """获取所有任务。"""
        return self._all_tasks()

    def update(self, task_id: int, **fields) -> dict:
        """更新任务字段。

        可写字段: subject, description, status, owner, claim_role, required_role
        s17 扩展: claimed_at, claim_source
        """
        task = self._load(task_id)
        writable = {
            "subject", "description", "status", "owner",
            "claim_role", "required_role",
            "claimed_at", "claim_source",
        }
        for key, value in fields.items():
            if key in writable:
                task[key] = value
        self._save(task)
        return task

    def delete(self, task_id: int):
        """逻辑删除任务。"""
        task = self._load(task_id)
        task["status"] = "deleted"
        self._save(task)

    def add_dependency(self, task_id: int, blocks_id: int):
        """添加依赖关系: task_id 完成会解锁 blocks_id。"""
        task = self._load(task_id)
        blocked = self._load(blocks_id)

        if blocks_id not in task["blocks"]:
            task["blocks"].append(blocks_id)
        if task_id not in blocked["blockedBy"]:
            blocked["blockedBy"].append(task_id)

        self._save(task)
        self._save(blocked)

    def remove_dependency(self, task_id: int, blocks_id: int):
        """移除依赖关系。"""
        task = self._load(task_id)
        blocked = self._load(blocks_id)

        if blocks_id in task["blocks"]:
            task["blocks"].remove(blocks_id)
        if task_id in blocked["blockedBy"]:
            blocked["blockedBy"].remove(task_id)

        self._save(task)
        self._save(blocked)

    def complete(self, task_id: int):
        """完成任务，自动解锁后续任务。"""
        task = self._load(task_id)
        task["status"] = "completed"
        self._save(task)

        for other in self._all_tasks():
            if task_id in other["blockedBy"]:
                other["blockedBy"].remove(task_id)
                self._save(other)

    def is_ready(self, task: dict) -> bool:
        """判断任务是否可以开工。"""
        return task["status"] == "pending" and not task["blockedBy"]

    def ready_list(self) -> list:
        """获取所有可以开工的任务。"""
        return [t for t in self._all_tasks() if self.is_ready(t)]

    def render(self) -> str:
        """渲染任务板为可读文本。"""
        tasks = self._all_tasks()
        if not tasks:
            return "（当前没有任务）"

        lines = []
        for t in tasks:
            status_icon = {
                "pending": "[ ]",
                "in_progress": "[>]",
                "completed": "[x]",
                "deleted": "[-]",
            }.get(t["status"], "[?]")

            blocked = f" (blocked by: {t['blockedBy']})" if t["blockedBy"] else ""
            owner = f" @{t['owner']}" if t["owner"] else ""
            lines.append(f"{status_icon} #{t['id']} {t['subject']}{owner}{blocked}")

        ready = self.ready_list()
        if ready:
            ready_ids = ", ".join("#" + str(t["id"]) for t in ready)
            lines.append(f"\n可开工: {ready_ids}")
        return "\n".join(lines)


# 工具 schemas
TASK_TOOLS = [
    {
        "name": "task_create",
        "description": "创建新任务。用于把大目标拆成小工作单元，持久化保存。",
        "input_schema": {
            "type": "object",
            "properties": {
                "subject": {"type": "string", "description": "任务一句话描述"},
                "description": {"type": "string", "description": "详细说明"},
                "owner": {"type": "string", "description": "负责人"}
            },
            "required": ["subject"]
        }
    },
    {
        "name": "task_update",
        "description": "更新任务状态或字段。",
        "input_schema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "integer", "description": "任务 ID"},
                "status": {
                    "type": "string",
                    "enum": ["pending", "in_progress", "completed", "deleted"],
                    "description": "新状态"
                },
                "subject": {"type": "string"},
                "description": {"type": "string"},
                "owner": {"type": "string"}
            },
            "required": ["task_id"]
        }
    },
    {
        "name": "task_get",
        "description": "查看单个任务详情。",
        "input_schema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "integer", "description": "任务 ID"}
            },
            "required": ["task_id"]
        }
    },
    {
        "name": "task_list",
        "description": "查看所有任务和依赖关系。",
        "input_schema": {
            "type": "object",
            "properties": {}
        }
    },
    {
        "name": "task_add_dependency",
        "description": "添加任务依赖: task_id 完成后会解锁 blocks_id。",
        "input_schema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "integer", "description": "先完成的任务 ID"},
                "blocks_id": {"type": "integer", "description": "被解锁的任务 ID"}
            },
            "required": ["task_id", "blocks_id"]
        }
    },
    {
        "name": "task_complete",
        "description": "完成任务，自动解锁后续依赖任务。",
        "input_schema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "integer", "description": "任务 ID"}
            },
            "required": ["task_id"]
        }
    },
]
