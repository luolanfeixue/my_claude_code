"""
s16: Team Protocols - 团队协议

核心: 团队协议 = 请求-响应 + request_id + 状态机。

设计要点:
  - ProtocolEnvelope: {type, from, to, request_id, payload, timestamp}
  - RequestRecord: {request_id, kind, from, to, status, ...}
  - 状态机: pending -> approved | rejected | expired
  - 持久化到 .team/requests/<id>.json
  - 普通消息走 inbox，协议请求走 requests 目录
"""
import json
import time
import uuid
from pathlib import Path


class ProtocolManager:
    """团队协议管理器。

    区分:
      - 普通消息 -> 走 inbox (s15)
      - 协议请求 -> 走 requests/<id>.json (s16)
    """

    def __init__(self, team_dir=".team", teammate_manager=None):
        self.team_dir = Path(team_dir)
        self.requests_dir = self.team_dir / "requests"
        self.requests_dir.mkdir(parents=True, exist_ok=True)
        self.teammate_manager = teammate_manager

    def _request_path(self, request_id):
        return self.requests_dir / f"{request_id}.json"

    def _new_id(self):
        return f"req_{uuid.uuid4().hex[:8]}"

    def _save(self, record):
        with open(self._request_path(record["request_id"]), "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, ensure_ascii=False)

    def _load(self, request_id):
        path = self._request_path(request_id)
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    # ---------- 协议 1: 优雅关机 ----------

    def request_shutdown(self, target):
        """发起关机请求，返回 request_id。"""
        request_id = self._new_id()
        record = {
            "request_id": request_id,
            "kind": "shutdown",
            "from": "lead",
            "to": target,
            "status": "pending",
            "created_at": time.time(),
        }
        self._save(record)

        # 发协议消息
        if self.teammate_manager:
            self.teammate_manager.send(
                "lead", target,
                content="请优雅关机 (graceful shutdown)",
                msg_type="shutdown_request",
                extra={"request_id": request_id},
            )

        return request_id

    def handle_shutdown_response(self, request_id, approve):
        """处理关机响应。"""
        record = self._load(request_id)
        if not record:
            return f"请求不存在: {request_id}"
        record["status"] = "approved" if approve else "rejected"
        record["responded_at"] = time.time()
        self._save(record)
        return f"关机请求 {request_id} -> {record['status']}"

    # ---------- 协议 2: 计划审批 ----------

    def submit_plan(self, name, plan_text):
        """队友提交计划请求审批。"""
        request_id = self._new_id()
        record = {
            "request_id": request_id,
            "kind": "plan_approval",
            "from": name,
            "to": "lead",
            "status": "pending",
            "plan": plan_text,
            "created_at": time.time(),
        }
        self._save(record)

        if self.teammate_manager:
            self.teammate_manager.send(
                name, "lead",
                content=f"计划审批请求: {plan_text[:50]}...",
                msg_type="plan_approval",
                extra={"request_id": request_id, "plan": plan_text},
            )

        return request_id

    def review_plan(self, request_id, approve, feedback=""):
        """lead 审批计划。"""
        record = self._load(request_id)
        if not record:
            return f"请求不存在: {request_id}"
        record["status"] = "approved" if approve else "rejected"
        record["feedback"] = feedback
        record["responded_at"] = time.time()
        self._save(record)

        if self.teammate_manager:
            self.teammate_manager.send(
                "lead", record["from"],
                content=feedback or ("approved" if approve else "rejected"),
                msg_type="plan_approval_response",
                extra={"request_id": request_id, "approve": approve},
            )

        return f"计划 {request_id} -> {record['status']}"

    # ---------- 查询 ----------

    def get_request(self, request_id):
        return self._load(request_id)

    def list_requests(self, status=None):
        """列出所有请求，可按 status 过滤。"""
        results = []
        for p in sorted(self.requests_dir.glob("req_*.json")):
            with open(p, "r", encoding="utf-8") as f:
                rec = json.load(f)
                if status is None or rec.get("status") == status:
                    results.append(rec)
        return results

    def expire_old(self, max_age_seconds=600):
        """将超过 max_age_seconds 仍 pending 的请求标记为 expired。"""
        now = time.time()
        changed = 0
        for p in self.requests_dir.glob("req_*.json"):
            with open(p, "r", encoding="utf-8") as f:
                rec = json.load(f)
            if rec.get("status") == "pending" and now - rec.get("created_at", 0) > max_age_seconds:
                rec["status"] = "expired"
                self._save(rec)
                changed += 1
        return changed


# 父智能体可用的工具 schemas
PROTOCOL_TOOLS = [
    {
        "name": "request_shutdown",
        "description": "向某个队友发起优雅关机请求。返回 request_id。",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "目标队友名字"}
            },
            "required": ["name"]
        }
    },
    {
        "name": "respond_shutdown",
        "description": "处理关机请求。approve=true 同意关闭，false 拒绝。",
        "input_schema": {
            "type": "object",
            "properties": {
                "request_id": {"type": "string"},
                "approve": {"type": "boolean"}
            },
            "required": ["request_id", "approve"]
        }
    },
    {
        "name": "submit_plan",
        "description": "提交计划请求 lead 审批。",
        "input_schema": {
            "type": "object",
            "properties": {
                "plan_text": {"type": "string"}
            },
            "required": ["plan_text"]
        }
    },
    {
        "name": "review_plan",
        "description": "审批某个 plan_approval 请求。",
        "input_schema": {
            "type": "object",
            "properties": {
                "request_id": {"type": "string"},
                "approve": {"type": "boolean"},
                "feedback": {"type": "string"}
            },
            "required": ["request_id", "approve"]
        }
    },
    {
        "name": "list_requests",
        "description": "列出协议请求，可按状态过滤。",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["pending", "approved", "rejected", "expired"]}
            }
        }
    },
]
