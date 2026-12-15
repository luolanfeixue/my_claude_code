"""
测试 13·06 协议层: 无状态 JSON-RPC + 每请求 _meta + 两层错误分离。
直接运行: cd my_claude_code/mini_cluade_code && python3 test/test_s19_mcp_protocol.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.mcp import (
    MockMCPServer, MCPClient, ScopedMcpServerConfig, ConnectionState,
    PROTOCOL_VERSION, SUPPORTED_VERSIONS,
    VERSION_KEY, CAPABILITIES_KEY, CLIENT_INFO_KEY, SERVER_INFO_KEY,
)


def _req(rid, method, params=None, *, version=PROTOCOL_VERSION,
         caps=None, include_info=True, omit_caps=False):
    """构造一个 JSON-RPC 请求, 可选地缺能力/缺身份/换版本。"""
    meta = {VERSION_KEY: version}
    if not omit_caps:
        meta[CAPABILITIES_KEY] = {} if caps is None else caps
    if include_info:
        meta[CLIENT_INFO_KEY] = {"name": "t-client", "version": "1.0.0"}
    body = dict(params or {})
    body["_meta"] = meta
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": body}


def _server():
    return MockMCPServer("notes", {"query": lambda a: f"rows:{a.get('n', 0)}",
                                   "list": lambda a: "items"})


def test_request_repeats_meta():
    """每个请求都自带 _meta (版本+能力), 服务器逐个独立校验。"""
    print("=" * 60)
    print("测试: 每请求重复 _meta")
    print("=" * 60)
    srv = _server()
    r1 = srv.handle(_req(1, "tools/list"))
    r2 = srv.handle(_req(2, "tools/list"))
    assert "result" in r1 and "result" in r2
    # 两个请求各自带 _meta, 都通过
    assert r1["result"]["resultType"] == "complete"
    assert r2["result"]["resultType"] == "complete"
    print("  两个独立请求都带 _meta 且各自通过 ✅")
    print()


def test_missing_capabilities_not_inferred():
    """去掉第 2 个请求的能力 -> -32602, 证明不沿用第 1 个请求的能力。"""
    print("=" * 60)
    print("测试: 能力不被推断 (缺能力 -> -32602)")
    print("=" * 60)
    srv = _server()
    ok = srv.handle(_req(1, "tools/list", caps={"tools": {}}))
    assert "result" in ok
    bad = srv.handle(_req(2, "tools/list", omit_caps=True))
    assert "error" in bad
    assert bad["error"]["code"] == -32602
    print(f"  请求1 有能力 -> 通过; 请求2 缺能力 -> {bad['error']['code']} (不沿用请求1) ✅")
    print()


def test_unsupported_version():
    """版本 2027-01-01 -> -32022, data 列出 requested/supported。"""
    print("=" * 60)
    print("测试: 不支持的版本 -> -32022")
    print("=" * 60)
    srv = _server()
    resp = srv.handle(_req(1, "tools/list", version="2027-01-01"))
    assert "error" in resp
    assert resp["error"]["code"] == -32022
    assert resp["error"]["data"]["requested"] == "2027-01-01"
    assert resp["error"]["data"]["supported"] == SUPPORTED_VERSIONS
    print(f"  -32022, data={resp['error']['data']} ✅")
    print()


def test_unknown_tool_is_result_not_error():
    """调不存在的工具 -> result.isError=True, 不是 error 信封 (两层错误分离)。"""
    print("=" * 60)
    print("测试: 工具错走 result.isError, 协议错走 error 信封")
    print("=" * 60)
    srv = _server()
    # 工具错 (窗口层): 在 result 里
    resp = srv.handle(_req(1, "tools/call", {"name": "nonexistent", "arguments": {}}))
    assert "result" in resp and "error" not in resp
    assert resp["result"]["resultType"] == "complete"
    assert resp["result"]["isError"] is True
    # 协议错 (门卫层): 未知 method 走 error 信封
    resp2 = srv.handle(_req(2, "bogus/method"))
    assert "error" in resp2 and resp2["error"]["code"] == -32601
    print("  未知工具 -> result.isError=True; 未知方法 -> error -32601 ✅")
    print()


def test_tools_list_deterministic_cacheable():
    """tools/list 确定性排序 + 缓存提示 + resultType + serverInfo。"""
    print("=" * 60)
    print("测试: tools/list 确定性排序 + 缓存提示")
    print("=" * 60)
    # 故意反序插入 handler
    srv = MockMCPServer("s", {"zebra": lambda a: "z", "apple": lambda a: "a",
                              "mango": lambda a: "m"})
    resp = srv.handle(_req(1, "tools/list"))
    result = resp["result"]
    names = [t["name"] for t in result["tools"]]
    assert names == sorted(names), f"未排序: {names}"
    assert result["resultType"] == "complete"
    assert "ttlMs" in result and "cacheScope" in result
    assert result["_meta"][SERVER_INFO_KEY]["name"] == "s"
    print(f"  排序: {names}; ttlMs={result['ttlMs']}, cacheScope={result['cacheScope']} ✅")
    print()


def test_discover_not_a_gate():
    """不先 discover 也能 tools/list; discover 返回 supportedVersions。"""
    print("=" * 60)
    print("测试: discover 不是门槛")
    print("=" * 60)
    srv = _server()
    # 直接 tools/list, 没有先 discover
    direct = srv.handle(_req(1, "tools/list"))
    assert "result" in direct
    # discover 本身也能用
    disc = srv.handle(_req(2, "server/discover"))
    assert disc["result"]["supportedVersions"] == SUPPORTED_VERSIONS
    assert "capabilities" in disc["result"]
    print("  直接 tools/list 通过; server/discover 返回版本/能力 ✅")
    print()


def test_client_info_optional():
    """省略 clientInfo 仍合法 (建议填, 非必填)。"""
    print("=" * 60)
    print("测试: clientInfo 可选")
    print("=" * 60)
    srv = _server()
    resp = srv.handle(_req(1, "tools/list", include_info=False))
    assert "result" in resp, f"省略 clientInfo 应仍合法, 却得到 {resp}"
    print("  省略 clientInfo -> 仍通过 ✅")
    print()


def test_client_envelope_unchanged_and_discover():
    """客户端: call_tool 对外 envelope 不变; discover() 可用; 协议错带 error_code。"""
    print("=" * 60)
    print("测试: 客户端 envelope 不变 + discover + 协议错分流")
    print("=" * 60)
    cfg = ScopedMcpServerConfig(name="srv", command="x")
    client = MCPClient(config=cfg, mock_handlers={"query": lambda a: f"rows: {a.get('n', 0)}"})
    client.connect()
    # 成功 envelope 形状与旧版一致
    r = client.call_tool("query", {"n": 3})
    assert r["ok"] is True and r["source"] == "mcp" and r["server"] == "srv" and r["tool"] == "query"
    assert "rows: 3" in r["content"]
    # 工具错: is_error True, 但无 error_code (走 result 层)
    r2 = client.call_tool("unknown", {})
    assert r2["ok"] is False and r2["is_error"] is True
    assert "error_code" not in r2
    # discover 可用
    d = client.discover()
    assert d["supportedVersions"] == SUPPORTED_VERSIONS
    # 协议错: 直接给服务器发缺能力请求, 客户端解析出 error_code
    bad_resp = client._server.handle(_req(99, "tools/list", omit_caps=True))
    parsed = client._parse_response(bad_resp, "query")
    assert parsed["is_error"] is True and parsed.get("error_code") == -32602
    print(f"  成功 envelope 不变; 工具错无 error_code; 协议错 error_code={parsed['error_code']} ✅")
    print()


if __name__ == "__main__":
    test_request_repeats_meta()
    test_missing_capabilities_not_inferred()
    test_unsupported_version()
    test_unknown_tool_is_result_not_error()
    test_tools_list_deterministic_cacheable()
    test_discover_not_a_gate()
    test_client_info_optional()
    test_client_envelope_unchanged_and_discover()
    print("=" * 60)
    print("全部 13·06 协议层测试通过 ✅")
    print("=" * 60)
