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

    # ---------- 调用层 ----------

    def call_tool(self, name: str, arguments: dict) -> dict:
        """调外部工具, 返回标准化结果 envelope."""
        if self.state != ConnectionState.CONNECTED:
            return {
                "ok": False,
                "content": f"Server {self.config.name} not connected: {self.state.value}",
                "is_error": True,
            }
        handler = self._handlers.get(name)
        if not handler:
            return {
                "ok": False,
                "content": f"Tool {name} not found in server {self.config.name}",
                "is_error": True,
            }
        try:
            result = handler(arguments)
            return {
                "ok": True,
                "content": result if isinstance(result, str) else json.dumps(result),
                "is_error": False,
                "source": "mcp",
                "server": self.config.name,
                "tool": name,
            }
        except Exception as e:
            return {
                "ok": False,
                "content": f"MCP tool {name} error: {e}",
                "is_error": True,
            }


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
