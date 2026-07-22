"""
测试 s19 + s19a: MCP & Plugin System。
直接运行: cd my_claude_code/mini_cluade_code && python3 test/test_s19_mcp.py
"""
import sys
import json
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.mcp import (
    MCPClient, MCPManager, PluginLoader, route_tool,
    ScopedMcpServerConfig, TransportKind, ConnectionState, CapabilityKind,
    prefixed_name, parse_prefixed_name, MCP_PREFIX,
)


def test_naming():
    """测试 mcp__{server}__{tool} 命名规则"""
    print("=" * 60)
    print("测试: 工具命名 mcp__{server}__{tool}")
    print("=" * 60)

    name = prefixed_name("postgres", "query")
    assert name == "mcp__postgres__query"
    print(f"  prefixed_name: postgres + query -> {name}")

    # 反向解析
    parsed = parse_prefixed_name("mcp__browser__open_tab")
    assert parsed == ("browser", "open_tab")
    print(f"  parse: mcp__browser__open_tab -> {parsed}")

    # 非 MCP 工具返回 None
    parsed_none = parse_prefixed_name("read_file")
    assert parsed_none is None
    print(f"  parse 非 MCP 工具: read_file -> None (正确)")

    # 缺双下划线
    parsed_bad = parse_prefixed_name("mcp__bad")
    assert parsed_bad is None
    print(f"  parse 缺双下划线: mcp__bad -> None (正确)")
    print("✅ 命名规则正常")
    print()


def test_connection_state_layer():
    """测试第 3 层: Connection State"""
    print("=" * 60)
    print("测试: Connection State (5 种状态)")
    print("=" * 60)

    config = ScopedMcpServerConfig(name="test", command="echo", transport=TransportKind.MOCK)
    client = MCPClient(config=config, mock_handlers={"foo": lambda a: "foo"})

    # 初始 PENDING
    assert client.state == ConnectionState.PENDING
    print(f"  初始: {client.state.value}")

    # connect 成功
    client.connect()
    assert client.state == ConnectionState.CONNECTED
    print(f"  connect(): {client.state.value}")

    # fail
    client.fail("boom")
    assert client.state == ConnectionState.FAILED
    assert client.error == "boom"
    print(f"  fail('boom'): {client.state.value}, error={client.error}")

    # needs_auth
    config_auth = ScopedMcpServerConfig(name="authsrv", command="x", needs_auth=True)
    auth_client = MCPClient(config=config_auth)
    auth_client.connect()
    assert auth_client.state == ConnectionState.NEEDS_AUTH
    print(f"  needs_auth: {auth_client.state.value}")

    # disconnect -> disabled
    client.disconnect()
    assert client.state == ConnectionState.DISABLED
    print(f"  disconnect(): {client.state.value}")
    print("✅ 5 种状态都正常")
    print()


def test_capability_layer():
    """测试第 4 层: Capability Layer (tools/resources/prompts/elicitation)"""
    print("=" * 60)
    print("测试: Capability Layer 暴露能力")
    print("=" * 60)

    config = ScopedMcpServerConfig(name="cap_test", command="x")
    handlers = {"query": lambda a: "q", "list": lambda a: "l", "open": lambda a: "o"}
    client = MCPClient(config=config, mock_handlers=handlers)
    client.connect()

    # 4 种能力
    assert client.list_capabilities(CapabilityKind.TOOLS) == ["query", "list", "open"]
    assert client.list_capabilities(CapabilityKind.RESOURCES) == []
    assert client.list_capabilities(CapabilityKind.PROMPTS) == []
    assert client.list_capabilities(CapabilityKind.ELICITATION) == []
    print(f"  tools: {client.list_capabilities(CapabilityKind.TOOLS)}")
    print(f"  resources/prompts/elicitation: 0 个 (教学版简化)")
    print("✅ Capability Layer 正常")
    print()


def test_call_tool_with_envelope():
    """测试调用工具, 返回统一 envelope"""
    print("=" * 60)
    print("测试: call_tool 返回统一 ToolResultEnvelope")
    print("=" * 60)

    config = ScopedMcpServerConfig(name="srv", command="x")
    client = MCPClient(config=config, mock_handlers={
        "query": lambda a: f"rows: {a.get('n', 0)}",
    })
    client.connect()

    # 成功
    result = client.call_tool("query", {"n": 3})
    assert result["ok"] is True
    assert result["source"] == "mcp"
    assert result["server"] == "srv"
    assert "rows: 3" in result["content"]
    print(f"  成功: ok=True, source=mcp, content='{result['content']}'")

    # 失败: 工具不存在
    result2 = client.call_tool("unknown", {})
    assert result2["ok"] is False
    assert result2["is_error"] is True
    print(f"  未知工具: ok=False, error='{result2['content'][:40]}'")

    # 失败: handler 抛错
    bad_client = MCPClient(config=ScopedMcpServerConfig(name="bad", command="x"),
                           mock_handlers={"boom": lambda a: 1/0})
    bad_client.connect()
    r3 = bad_client.call_tool("boom", {})
    assert r3["ok"] is False
    assert "error" in r3["content"].lower()
    print(f"  handler 抛错: ok=False, content='{r3['content'][:50]}'")
    print("✅ call_tool envelope 正常")
    print()


def test_mcp_manager_routing():
    """测试 MCPManager 统一路由"""
    print("=" * 60)
    print("测试: MCPManager 路由 mcp__{srv}__{tool}")
    print("=" * 60)

    mgr = MCPManager()

    # 注册 2 个 server
    c1 = MCPClient(config=ScopedMcpServerConfig(name="db", command="x"),
                   mock_handlers={"query": lambda a: "db-result"})
    c2 = MCPClient(config=ScopedMcpServerConfig(name="web", command="y"),
                   mock_handlers={"open": lambda a: "web-result"})

    assert mgr.register_client(c1) is True
    assert mgr.register_client(c2) is True
    print(f"  注册 2 个 server: db + web")

    # 工具合并
    specs = mgr.get_all_tool_specs()
    names = [s["name"] for s in specs]
    assert "mcp__db__query" in names
    assert "mcp__web__open" in names
    print(f"  工具池: {names}")

    # 路由调用
    r = mgr.call("mcp__db__query", {"sql": "SELECT 1"})
    assert r["ok"] is True
    assert "db-result" in r["content"]
    print(f"  mcp__db__query -> {r['content']}")

    r2 = mgr.call("mcp__web__open", {"target": "google.com"})
    assert "web-result" in r2["content"]
    print(f"  mcp__web__open -> {r2['content']}")

    # 未知工具
    r3 = mgr.call("mcp__db__unknown", {})
    assert r3["ok"] is False
    print(f"  未知工具: ok=False")

    # is_mcp_tool 判定
    assert mgr.is_mcp_tool("mcp__db__query") is True
    assert mgr.is_mcp_tool("read_file") is False
    print(f"  is_mcp_tool 区分正确")

    # list_servers
    servers = mgr.list_servers()
    assert len(servers) == 2
    assert all(s["state"] == "connected" for s in servers)
    print(f"  list_servers: 2 个全部 connected")
    print("✅ MCPManager 路由正常")
    print()


def test_route_tool_unified():
    """测试 route_tool: native + mcp 一条线"""
    print("=" * 60)
    print("测试: route_tool 统一入口 (native vs mcp)")
    print("=" * 60)

    mgr = MCPManager()
    c = MCPClient(config=ScopedMcpServerConfig(name="fs", command="x"),
                  mock_handlers={"read": lambda a: f"file: {a.get('p', '?')}"})
    mgr.register_client(c)

    native = {"calculator": lambda a: str(eval(a["expr"]))}

    # native
    r1 = route_tool("calculator", {"expr": "2+3"}, native, None)
    assert r1["ok"] is True
    assert r1["source"] == "native"
    assert r1["content"] == "5"
    print(f"  calculator (native) -> {r1['content']}")

    # mcp
    r2 = route_tool("mcp__fs__read", {"p": "/x.txt"}, native, mgr)
    assert r2["ok"] is True
    assert r2["source"] == "mcp"
    print(f"  mcp__fs__read (mcp) -> {r2['content']}")

    # 未知
    r3 = route_tool("nonexistent", {}, native, mgr)
    assert r3["ok"] is False
    print(f"  nonexistent -> ok=False")
    print("✅ route_tool 统一入口正常")
    print()


def test_plugin_loader():
    """测试 PluginLoader 发现 + 解析"""
    print("=" * 60)
    print("测试: PluginLoader 发现 .claude-plugin/plugin.json")
    print("=" * 60)

    test_dir = "test_s19_plugin"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()
    Path(test_dir, ".claude-plugin").mkdir()
    manifest = {
        "name": "my-plugin",
        "version": "1.0.0",
        "mcpServers": {
            "postgres": {
                "command": "npx",
                "args": ["-y", "@mcp/postgres"],
                "transport": "stdio",
                "needs_auth": False,
            },
            "browser": {
                "command": "node",
                "args": ["browser.js"],
                "transport": "stdio",
                "needs_auth": True,
            },
        },
    }
    Path(test_dir, ".claude-plugin", "plugin.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    print(f"  写入 manifest: 2 servers (postgres + browser)")

    loader = PluginLoader(workspace=test_dir)
    discovered = loader.discover()
    assert len(discovered) == 1
    assert discovered[0]["name"] == "my-plugin"
    print(f"  发现 manifest: {discovered[0]['name']}")

    # 转 ScopedMcpServerConfig
    configs = loader.to_server_configs(scope="project")
    assert len(configs) == 2
    assert {c.name for c in configs} == {"postgres", "browser"}
    postgres = next(c for c in configs if c.name == "postgres")
    browser = next(c for c in configs if c.name == "browser")
    assert postgres.transport == TransportKind.STDIO
    assert browser.needs_auth is True
    print(f"  转 2 个 ScopedMcpServerConfig")
    print(f"    postgres: transport={postgres.transport.value}, auth={postgres.needs_auth}")
    print(f"    browser:  transport={browser.transport.value}, auth={browser.needs_auth}")

    shutil.rmtree(test_dir)
    print("✅ PluginLoader 正常")
    print()


def test_6_layer_capability_map():
    """测试 s19a 6 层能力地图 (概念性验证)"""
    print("=" * 60)
    print("测试: s19a 6 层能力地图")
    print("=" * 60)

    # 1. Config Layer
    config = ScopedMcpServerConfig(name="s1", command="x", transport=TransportKind.STDIO)
    assert config.to_dict()["name"] == "s1"
    print(f"  1. Config:        {config.to_dict()['name']} (transport={config.to_dict()['transport']})")

    # 2. Transport Layer
    assert TransportKind.STDIO.value == "stdio"
    assert TransportKind.HTTP.value == "http"
    assert TransportKind.SSE.value == "sse"
    assert TransportKind.MOCK.value == "mock"
    print(f"  2. Transport:     stdio/http/sse/websocket/mock (5 种)")

    # 3. Connection State
    assert ConnectionState.CONNECTED.value == "connected"
    assert ConnectionState.NEEDS_AUTH.value == "needs-auth"
    print(f"  3. ConnState:     connected/pending/failed/needs-auth/disabled (5 种)")

    # 4. Capability
    assert CapabilityKind.TOOLS.value == "tools"
    assert CapabilityKind.RESOURCES.value == "resources"
    assert CapabilityKind.PROMPTS.value == "prompts"
    assert CapabilityKind.ELICITATION.value == "elicitation"
    print(f"  4. Capability:    tools/resources/prompts/elicitation (4 种)")

    # 5. Auth Layer
    assert config.needs_auth is False
    auth_cfg = ScopedMcpServerConfig(name="s2", command="y", needs_auth=True)
    assert auth_cfg.needs_auth is True
    print(f"  5. Auth:          needs_auth bool")

    # 6. Router Integration
    mgr = MCPManager()
    c = MCPClient(config=config, mock_handlers={"x": lambda a: "ok"})
    mgr.register_client(c)
    r = route_tool("mcp__s1__x", {}, {}, mgr)
    assert r["ok"] is True
    print(f"  6. Router:        mcp__s1__x -> {r['content']}")
    print("✅ 6 层能力地图全部就位")
    print()


def test_integration_with_agent():
    """测试整合: MiniAgent 自动加载 plugin + 工具池合并"""
    print("=" * 60)
    print("测试: MiniAgent 整合 MCP")
    print("=" * 60)

    test_dir = "test_s19_agent"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    Path(test_dir).mkdir()

    # 写 1 个 plugin manifest
    plugin_dir = Path(test_dir) / ".claude-plugin"
    plugin_dir.mkdir()
    (plugin_dir / "plugin.json").write_text(json.dumps({
        "name": "demo-plugin",
        "version": "1.0.0",
        "mcpServers": {
            "demo": {
                "command": "echo",
                "args": ["hi"],
                "transport": "mock",
            },
        },
    }), encoding="utf-8")

    from src.agent import MiniAgent
    agent = MiniAgent(workspace=test_dir, permission_mode="default",
                      permissions_path=f"{test_dir}/.perm.json")

    # 验证 MCPManager 挂载
    assert agent.ctx.mcp_manager is not None
    servers = agent.ctx.mcp_manager.list_servers()
    assert len(servers) == 1
    assert servers[0]["name"] == "demo"
    assert servers[0]["state"] == "connected"
    print(f"  MCP server 'demo' 已注册, state=connected")

    # 工具池合并: 1 个 mcp tool
    specs = agent.ctx.mcp_manager.get_all_tool_specs()
    assert len(specs) == 3  # query / list / open (mock 全部)
    names = {s["name"] for s in specs}
    assert "mcp__demo__query" in names
    assert "mcp__demo__list" in names
    assert "mcp__demo__open" in names
    print(f"  工具池合并: {len(specs)} 个 MCP 工具")
    print(f"    {sorted(names)}")

    # 实际调一个 MCP 工具
    from src.tools import run_tool
    from src.context import ToolUseContext
    ctx = ToolUseContext(cwd=test_dir)
    ctx.mcp_manager = agent.ctx.mcp_manager
    result = run_tool("mcp__demo__query", {"sql": "SELECT 1"}, ctx=ctx)
    assert "demo" in result["content"] or "ok" in result["content"]
    print(f"  run_tool('mcp__demo__query', {{'sql': 'SELECT 1'}}) -> {result['content']}")

    shutil.rmtree(test_dir)
    print("✅ MiniAgent 整合正常")
    print()


if __name__ == "__main__":
    test_naming()
    test_connection_state_layer()
    test_capability_layer()
    test_call_tool_with_envelope()
    test_mcp_manager_routing()
    test_route_tool_unified()
    test_plugin_loader()
    test_6_layer_capability_map()
    test_integration_with_agent()
    print("=" * 60)
    print("全部 s19/s19a 测试通过 ✅")
    print("=" * 60)
