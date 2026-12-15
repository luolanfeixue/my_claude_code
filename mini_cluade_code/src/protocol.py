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
        "description": "向一个队友发起优雅关机请求，返回 request_id（请求进入对方邮箱，等对方用 respond_shutdown 回应后才生效）。用于需要队友确认、让它处理完手头工作再退出时。不要用于直接强制关闭（用 shutdown_teammate）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "目标队友名字（须已存在，见 list_teammates）"}
            },
            "required": ["name"]
        }
    },
    {
        "name": "respond_shutdown",
        "description": "回应一个发给自己的关机请求：approve=true 同意关闭，false 拒绝（把请求状态改为 approved/rejected）。用于收到 shutdown_request 消息、需要表态时。不要用于发起关机（用 request_shutdown），也不要用于审批计划（用 review_plan）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "request_id": {"type": "string", "description": "关机请求 ID（字符串，来自收到的 shutdown_request 消息或 request_shutdown 的返回）"},
                "approve": {"type": "boolean", "description": "true 同意关闭自己，false 拒绝关机"}
            },
            "required": ["request_id", "approve"]
        }
    },
    {
        "name": "submit_plan",
        "description": "提交一份计划，生成 plan_approval 请求并返回 request_id（计划送给 lead 审批，审批结果会以消息回传）。用于动手执行前需要 lead 批准方案时。不要用于审批别人的计划（用 review_plan），也不要用于直接派活（用 send_to_teammate）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "plan_text": {"type": "string", "description": "计划全文，供 lead 审批"}
            },
            "required": ["plan_text"]
        }
    },
    {
        "name": "review_plan",
        "description": "审批一个 plan_approval 请求：approve=true 通过，false 驳回（结果和 feedback 会发消息回传给提交者；feedback 为空时只回传 approved/rejected）。用于 lead 收到计划审批请求、需要表态时。不要用于提交计划（用 submit_plan），也不要用于回应关机请求（用 respond_shutdown）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "request_id": {"type": "string", "description": "计划审批请求 ID（字符串，来自 submit_plan 的返回或收到的 plan_approval 消息）"},
                "approve": {"type": "boolean", "description": "true 通过计划，false 驳回"},
                "feedback": {"type": "string", "description": "审批意见（可选），会原样发给提交者；驳回时建议写明原因"}
            },
            "required": ["request_id", "approve"]
        }
    },
    {
        "name": "list_requests",
        "description": "列出所有协议请求（关机和计划审批），可按状态过滤。用于查看有哪些待处理/已处理的请求、查找 request_id 时。不要用于查看任务板（用 task_list），也不要用于查看团队名册（用 list_teammates）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["pending", "approved", "rejected", "expired"], "description": "按状态过滤（可选）：pending 待处理 / approved 已通过 / rejected 已驳回 / expired 已过期；不填列出全部"}
            },
            "required": []
        }
    },
]
