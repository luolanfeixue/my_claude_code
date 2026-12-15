"""
s19 + s19a: MCP & Plugin System (MCP 与插件系统)

核心: 工具不必都写死在主程序里。外部进程也可以把能力接进你的 agent。

设计要点:
  - 6 层能力地图 (s19a):
      1. Config Layer      server 配置
      2. Transport Layer   连接通道 (stdio / http / sse)
      3. Connection State  connected / pending / failed / needs-auth / disabled
      4. Capability Layer  tools / resources / prompts / elicitation
      5. Auth Layer        是否需要认证
      6. Router Integration 接回 tool router / permission / notifications
  - 命名规则: mcp__{server}__{tool}
  - plugin 负责发现, server 负责连接, tool 负责调用
  - 教学版: transport 用 mock 内存实现, 不真的启进程
  - MCP 工具仍走同一条 permission 管道 (s07)
"""
import json
import time
from enum import Enum
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------------------------
# 命名与常量
# ---------------------------------------------------------------------------

MCP_PREFIX = "mcp__"


def prefixed_name(server: str, tool: str) -> str:
    """生成 mcp__{server}__{tool} 形式的工具名."""
    return f"{MCP_PREFIX}{server}__{tool}"


def parse_prefixed_name(name: str) -> Optional[tuple[str, str]]:
    """解析 mcp__{server}__{tool}, 返回 (server, tool) 或 None."""
    if not name.startswith(MCP_PREFIX):
        return None
    rest = name[len(MCP_PREFIX):]
    if "__" not in rest:
        return None
    server, tool = rest.split("__", 1)
    return server, tool


# ---------------------------------------------------------------------------
# 13·06 协议层: 无状态 JSON-RPC + 每请求 _meta (modern MCP 2026-07-28)
# ---------------------------------------------------------------------------

PROTOCOL_VERSION = "2026-07-28"
SUPPORTED_VERSIONS = [PROTOCOL_VERSION]
VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
CAPABILITIES_KEY = "io.modelcontextprotocol/clientCapabilities"
CLIENT_INFO_KEY = "io.modelcontextprotocol/clientInfo"
SERVER_INFO_KEY = "io.modelcontextprotocol/serverInfo"


class MockMCPServer:
    """无状态 JSON-RPC 服务器 (教学版, 不启真实进程).

    核心不变量 (13·06):
      - 每个请求独立校验, 绝不从连接/上一个请求推断版本或能力。
      - 协议错走 error 信封 (带 code); 工具错走 result 内 isError。
      - 成功结果带 resultType=complete + serverInfo。
      - tools/list 确定性排序 + 缓存提示。
      - server/discover 不是门槛, 客户端可直接 tools/list。
    """

    def __init__(self, name: str, handlers: dict,
                 capabilities: dict = None, needs_auth: bool = False):
        self.name = name
        self.server_info = {"name": name, "version": "1.0.0"}
        self._handlers = handlers
        self._capabilities = capabilities or {"tools": {"listChanged": False}}
        self._needs_auth = needs_auth

    # ---------- 入口: 处理一个 JSON-RPC 请求 ----------

    def handle(self, request: dict) -> Optional[dict]:
        """处理一个请求, 返回响应; 通知 (无 id) 返回 None。"""
        if "id" not in request:
            return None  # 通知, 不期望响应
        invalid = self._validate(request)
        if invalid is not None:
            return invalid
        request_id = request["id"]
        method = request["method"]
        params = request.get("params", {})

        if method == "server/discover":
            result = self._complete_result({
                "supportedVersions": SUPPORTED_VERSIONS.copy(),
                "capabilities": self._capabilities.copy(),
                "instructions": f"Server {self.name}: mock tools.",
            }, ttl_ms=3_600_000, cache_scope="public")
        elif method == "tools/list":
            tools = sorted(
                [{"name": n, "description": f"Mock tool {n} from {self.name}.",
                  "inputSchema": {"type": "object", "properties": {}, "required": []}}
                 for n in self._handlers],
                key=lambda t: t["name"],
            )
            result = self._complete_result({"tools": tools}, ttl_ms=30_000, cache_scope="public")
        elif method == "tools/call":
            result = self._call_tool(params)
        else:
            return self._rpc_error(request_id, -32601, f"Method not found: {method}")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    # ---------- 每请求校验 (只看当前请求) ----------

    def _validate(self, request: dict) -> Optional[dict]:
        request_id = request.get("id")
        if request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
            return self._rpc_error(request_id, -32600, "Invalid Request")
        params = request.get("params")
        if not isinstance(params, dict):
            return self._rpc_error(request_id, -32602, "params must be an object")
        meta = params.get("_meta")
        if not isinstance(meta, dict):
            return self._rpc_error(request_id, -32602, "params._meta is required")
        version = meta.get(VERSION_KEY)
        if not isinstance(version, str):
            return self._rpc_error(request_id, -32602, f"{VERSION_KEY} is required")
        if version not in SUPPORTED_VERSIONS:
            return self._rpc_error(request_id, -32022, "Unsupported protocol version",
                                   {"requested": version, "supported": SUPPORTED_VERSIONS.copy()})
        if not isinstance(meta.get(CAPABILITIES_KEY), dict):
            return self._rpc_error(request_id, -32602, f"{CAPABILITIES_KEY} is required")
        # clientInfo 建议填, 非必填; 填了就要格式正确
        info = meta.get(CLIENT_INFO_KEY)
        if info is not None and (
            not isinstance(info, dict)
            or not isinstance(info.get("name"), str)
            or not isinstance(info.get("version"), str)
        ):
            return self._rpc_error(request_id, -32602, f"{CLIENT_INFO_KEY} is malformed")
        # 每请求授权 (生命周期第 7 步): handler 运行前先验
        if self._needs_auth and not meta.get("authorization"):
            return self._rpc_error(request_id, -32001, "Authorization required")
        return None

    # ---------- tools/call: 工具错走 result.isError ----------

    def _call_tool(self, params: dict) -> dict:
        name = params.get("name")
        arguments = params.get("arguments", {})
        handler = self._handlers.get(name)
        if not handler:
            return self._complete_result({
                "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
                "isError": True,
            })
        try:
            out = handler(arguments)
            text = out if isinstance(out, str) else json.dumps(out)
            return self._complete_result({
                "content": [{"type": "text", "text": text}], "isError": False,
            })
        except Exception as e:
            return self._complete_result({
                "content": [{"type": "text", "text": f"MCP tool {name} error: {e}"}],
                "isError": True,
            })

    # ---------- 结果/错误信封 ----------

    def _complete_result(self, payload: dict, ttl_ms: int = None,
                         cache_scope: str = None) -> dict:
        result = {"resultType": "complete", **payload,
                  "_meta": {SERVER_INFO_KEY: self.server_info.copy()}}
        if ttl_ms is not None:
            result["ttlMs"] = ttl_ms
            result["cacheScope"] = cache_scope or "private"
        return result

    def _rpc_error(self, request_id, code: int, message: str, data=None) -> dict:
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": request_id, "error": error}


# ---------------------------------------------------------------------------
# 6 层能力地图 (s19a)
# ---------------------------------------------------------------------------

class ConnectionState(str, Enum):
    PENDING = "pending"
    CONNECTED = "connected"
    FAILED = "failed"
    NEEDS_AUTH = "needs-auth"
    DISABLED = "disabled"


class CapabilityKind(str, Enum):
    TOOLS = "tools"
    RESOURCES = "resources"
    PROMPTS = "prompts"
    ELICITATION = "elicitation"


class TransportKind(str, Enum):
    STDIO = "stdio"
    HTTP = "http"
    SSE = "sse"
    WEBSOCKET = "websocket"
    MOCK = "mock"  # 教学版用, 不启真实进程


# ---------------------------------------------------------------------------
# ScopedMcpServerConfig (s19a 第 1 层)
# ---------------------------------------------------------------------------

class ScopedMcpServerConfig:
    """带 scope 的 server 配置. 教学版 3 种 scope:
      - user:    全局 (家目录)
      - project: 项目根 (<workspace>)
      - local:   临时覆盖 (测试用)
    """
    def __init__(self, name: str, command: str, args: list[str] = None,
                 env: dict = None, transport: TransportKind = TransportKind.MOCK,
                 scope: str = "project", needs_auth: bool = False):
        self.name = name
        self.command = command
        self.args = args or []
        self.env = env or {}
        self.transport = transport
        self.scope = scope
        self.needs_auth = needs_auth

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "command": self.command,
            "args": self.args,
            "env": self.env,
            "transport": self.transport.value,
            "scope": self.scope,
            "needs_auth": self.needs_auth,
        }


# ---------------------------------------------------------------------------
# MCPClient (s19 第 1 件事: 外部进程通信)
# ---------------------------------------------------------------------------

class MCPClient:
    """教学版 MCP 客户端.

    真实系统: 通过 stdio / http / sse 启子进程.
    教学版: 直接用 in-memory handler 模拟, 测试时方便.

    关键 API:
      - connect() / disconnect()
      - list_tools() / list_resources() / list_prompts()
      - call_tool(name, args)
    """

    def __init__(self, config: ScopedMcpServerConfig, mock_handlers: dict = None):
        self.config = config
        self.state = ConnectionState.PENDING
        self.error = None
        # mock_handlers: {"tool_name": handler_func} 仅教学用
        self._handlers = mock_handlers or {}
        # 暴露的能力: tools/resources/prompts/elicitation
        self._capabilities = {
            CapabilityKind.TOOLS: list(self._handlers.keys()),
            CapabilityKind.RESOURCES: [],
            CapabilityKind.PROMPTS: [],
            CapabilityKind.ELICITATION: [],
        }
        # 13·06: 内置一个无状态 JSON-RPC 服务器 (mock 传输的对端)
        self._server = MockMCPServer(
            name=config.name, handlers=self._handlers, needs_auth=config.needs_auth,
        )
        # 客户端自报身份 (建议填, 非凭据)
        self._client_info = {"name": "mini-claude-client", "version": "1.0.0"}
        self._next_id = 0

    # ---------- Connection State Layer ----------

    def connect(self) -> bool:
        """连接. 教学版直接成功 (除非 needs_auth)."""
        if self.config.needs_auth:
            self.state = ConnectionState.NEEDS_AUTH
            return False
        self.state = ConnectionState.CONNECTED
        return True

    def disconnect(self):
        self.state = ConnectionState.DISABLED

    def fail(self, reason: str):
        self.state = ConnectionState.FAILED
        self.error = reason

    # ---------- Capability Layer ----------

    def list_capabilities(self, kind: CapabilityKind) -> list:
        return self._capabilities.get(kind, [])

    def list_tools(self) -> list[str]:
        return self._capabilities[CapabilityKind.TOOLS]

    # ---------- 调用层 (13·06: 内部走 JSON-RPC, 对外 envelope 不变) ----------

    def _build_request(self, method: str, params: dict = None, *,
                       version: str = PROTOCOL_VERSION,
                       capabilities: dict = None,
                       include_client_info: bool = True) -> dict:
        """构造一个自描述请求: 每次都重新带上 _meta (版本+能力+身份)。"""
        self._next_id += 1
        meta = {
            VERSION_KEY: version,
            CAPABILITIES_KEY: {} if capabilities is None else capabilities,
        }
        if include_client_info:
            meta[CLIENT_INFO_KEY] = self._client_info.copy()
        body = dict(params or {})
        body["_meta"] = meta
        return {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": body}

    def discover(self) -> dict:
        """调 server/discover 拿回版本/能力/说明。不是门槛, 可直接 tools/list。"""
        request = self._build_request("server/discover")
        response = self._server.handle(request)
        if response and "result" in response:
            return response["result"]
        return response or {}

    def call_tool(self, name: str, arguments: dict) -> dict:
        """调外部工具, 返回标准化结果 envelope (对外形状与旧版一致)。

        内部: 构造 JSON-RPC 请求 -> 无状态服务器校验/处理 -> 解析回 envelope。
        传输层 (state) 只决定能不能送信; 协议校验由服务器每请求独立做。
        """
        # 传输生命周期检查 (不是协议 gate)
        if self.state != ConnectionState.CONNECTED:
            return {
                "ok": False,
                "content": f"Server {self.config.name} not connected: {self.state.value}",
                "is_error": True,
            }
        request = self._build_request("tools/call", {"name": name, "arguments": arguments})
        response = self._server.handle(request)
        return self._parse_response(response, name)

    def _parse_response(self, response: Optional[dict], name: str) -> dict:
        """把 JSON-RPC 响应映射回平铺 envelope。两层错误在这里分流。"""
        if response is None:
            return {"ok": False, "content": "No response (notification?)", "is_error": True}
        # 协议错 (门卫): error 信封
        if "error" in response:
            err = response["error"]
            return {
                "ok": False,
                "content": f"[{err.get('code')}] {err.get('message')}",
                "is_error": True,
                "error_code": err.get("code"),
            }
        # 结果 (窗口): resultType=complete, 工具错在 isError
        result = response.get("result", {})
        is_error = bool(result.get("isError", False))
        content_blocks = result.get("content", [])
        text = "\n".join(b.get("text", "") for b in content_blocks if b.get("type") == "text")
        envelope = {
            "ok": not is_error,
            "content": text,
            "is_error": is_error,
            "source": "mcp",
            "server": self.config.name,
            "tool": name,
        }
        return envelope


# ---------------------------------------------------------------------------
# PluginLoader (s19 第 1 步: 发现)
# ---------------------------------------------------------------------------

class PluginLoader:
    """扫描并加载 plugin manifests.

    支持的 manifest 位置:
      - <workspace>/.claude-plugin/plugin.json
      - <workspace>/plugins/<name>/plugin.json

    manifest 格式:
      {
          "name": "my-db-tools",
          "version": "1.0.0",
          "mcpServers": {
              "postgres": {
                  "command": "npx",
                  "args": ["-y", "..."],
                  "env": {},
                  "transport": "stdio",
                  "needs_auth": false
              }
          }
      }
    """

    def __init__(self, workspace: str = "."):
        self.workspace = Path(workspace)

    def discover(self) -> list[dict]:
        """发现所有 plugin manifests."""
        manifests = []
        # 单一 .claude-plugin/plugin.json
        main = self.workspace / ".claude-plugin" / "plugin.json"
        if main.exists():
            manifests.append(self._load(main))
        # 多个 plugins/*/plugin.json
        plugins_dir = self.workspace / "plugins"
        if plugins_dir.exists():
            for p in plugins_dir.glob("*/plugin.json"):
                manifests.append(self._load(p))
        return manifests

    def _load(self, path: Path) -> dict:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["_path"] = str(path)
        return data

    def to_server_configs(self, scope: str = "project") -> list[ScopedMcpServerConfig]:
        """把 manifests 转成 ScopedMcpServerConfig 列表."""
        configs = []
        for m in self.discover():
            for srv_name, srv_def in m.get("mcpServers", {}).items():
                transport = TransportKind(srv_def.get("transport", "mock"))
                configs.append(ScopedMcpServerConfig(
                    name=srv_name,
                    command=srv_def.get("command", ""),
                    args=srv_def.get("args", []),
                    env=srv_def.get("env", {}),
                    transport=transport,
                    scope=scope,
                    needs_auth=srv_def.get("needs_auth", False),
                ))
        return configs


# ---------------------------------------------------------------------------
# MCPManager (第 3 件事: 统一路由器)
# ---------------------------------------------------------------------------

class MCPManager:
    """管理所有 MCP clients, 提供统一工具池 + 统一路由.

    关键方法:
      - register_client(client)  挂载一个 client
      - get_all_tools()          获取全部 MCP 工具定义 (合并 native 工具池)
      - call(prefixed_name, args)  路由调用
    """

    def __init__(self):
        # server_name -> MCPClient
        self.clients: dict[str, MCPClient] = {}
        # tool_name (mcp__{srv}__{tool}) -> server_name
        self._tool_to_server: dict[str, str] = {}

    def register_client(self, client: MCPClient) -> bool:
        """注册 client. 失败/未连接也允许注册, 但其工具不可调."""
        srv_name = client.config.name
        if srv_name in self.clients:
            return False
        # 自动 connect
        if client.state == ConnectionState.PENDING:
            client.connect()
        self.clients[srv_name] = client
        # 索引工具
        for tool in client.list_tools():
            self._tool_to_server[prefixed_name(srv_name, tool)] = srv_name
        return True

    def get_all_tool_specs(self) -> list[dict]:
        """获取全部 MCP 工具定义 (Anthropic tool schema 格式)."""
        specs = []
        for prefixed, srv in self._tool_to_server.items():
            client = self.clients[srv]
            # 教学版: 简单 schema, 真实系统应从 server 拉完整 schema
            specs.append({
                "name": prefixed,
                "description": f"[MCP:{srv}] external tool from {client.config.command}",
                "input_schema": {"type": "object", "properties": {}},
            })
        return specs

    def call(self, prefixed_name: str, arguments: dict) -> dict:
        """统一路由: 调 MCP 工具. 结果统一为 ToolResultEnvelope."""
        srv = self._tool_to_server.get(prefixed_name)
        if not srv:
            return {
                "ok": False,
                "content": f"Unknown MCP tool: {prefixed_name}",
                "is_error": True,
            }
        client = self.clients[srv]
        # prefixed_name 形如 mcp__{srv}__{tool}, 解析出原始 tool 名
        parsed = parse_prefixed_name(prefixed_name)
        if not parsed:
            return {"ok": False, "content": f"Bad MCP name: {prefixed_name}", "is_error": True}
        _, original_tool = parsed
        return client.call_tool(original_tool, arguments)

    def is_mcp_tool(self, name: str) -> bool:
        return name.startswith(MCP_PREFIX)

    def list_servers(self) -> list[dict]:
        """列出所有 server 状态."""
        return [{
            "name": c.config.name,
            "state": c.state.value,
            "transport": c.config.transport.value,
            "scope": c.config.scope,
            "tool_count": len(c.list_tools()),
            "error": c.error,
        } for c in self.clients.values()]


# ---------------------------------------------------------------------------
# Router Integration Layer (第 6 层: 接入主循环)
# ---------------------------------------------------------------------------

def route_tool(tool_name: str, tool_input: dict,
               native_handlers: dict, mcp_manager: MCPManager = None) -> dict:
    """统一工具路由: native vs MCP.

    教学版: 把 dispatch map 和 MCP manager 拼成一条线.
    真实系统: 还要过 permission (s07), hook (s08), tool_result envelope (s02a).
    """
    # 1. MCP 工具
    if mcp_manager and mcp_manager.is_mcp_tool(tool_name):
        return mcp_manager.call(tool_name, tool_input)

    # 2. 本地原生工具
    handler = native_handlers.get(tool_name)
    if not handler:
        return {
            "ok": False,
            "content": f"Unknown tool: {tool_name}",
            "is_error": True,
        }
    try:
        out = handler(tool_input)
        return {
            "ok": True,
            "content": out if isinstance(out, str) else json.dumps(out),
            "is_error": False,
            "source": "native",
        }
    except Exception as e:
        return {
            "ok": False,
            "content": f"Tool {tool_name} error: {e}",
            "is_error": True,
        }
