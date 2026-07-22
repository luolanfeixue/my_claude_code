# W04 · LangGraph 进阶示例

7 个独立可跑的脚本，对应 W04-LangGraph进阶.md 的 9 个小节。

## 文件清单

| 文件 | W04 章节 | 主题 | 关键 API |
|------|----------|------|----------|
| `01_subgraph.py` | §一 | 子图（把图当节点） | `add_node("x", subgraph)` |
| `02_parallel_fanout.py` | §二 | 并行节点 (fan-out/fan-in) | 多条 `add_edge` |
| `03_send_dynamic.py` | §三 | Send API 动态 fan-out | `Send("worker", {...})` |
| `04_checkpointer.py` | §四 | Checkpointer + 时间旅行 | `MemorySaver` / `SqliteSaver` |
| `05_human_in_the_loop.py` | §五 | Human-in-the-Loop | `interrupt` / `Command(resume=...)` |
| `06_streaming.py` | §六 | Streaming 4 种模式 | `stream_mode="values|updates|messages|debug"` |
| `07_customer_support_agent.py` | §九 | 客服 Agent 实战 | 综合 |
| `langgraph.json` | §七 | LangGraph Studio 配置 | `langgraph dev` |

## 跑前准备

```bash
# 1. .env 放 ANTHROPIC_API_KEY (DashScope key)
cd /path/to/lang_graph_run
cat ../.env  # 应该包含 ANTHROPIC_API_KEY=sk-...

# 2. 装依赖
pip install langgraph langchain-anthropic langchain-core python-dotenv
```

## 单独跑每个示例

```bash
cd /path/to/lang_graph_run

# 不调 LLM 的 (1, 2, 3, 4, 5)
python advanced/01_subgraph.py
python advanced/02_parallel_fanout.py
python advanced/03_send_dynamic.py
python advanced/04_checkpointer.py
python advanced/05_human_in_the_loop.py

# 调 LLM 的 (6, 7)
python advanced/06_streaming.py
python advanced/07_customer_support_agent.py
```

## 用 LangGraph Studio 可视化

```bash
pip install langgraph-cli

cd /path/to/lang_graph_run/advanced
langgraph dev
# 浏览器打开 http://localhost:8123
# 选 graph: customer_support_agent
```

## W04 核心心智总结

```text
入门会画图, 进阶才能上线

子图 (subgraph)    → 主图嵌套子图, 状态按字段名自动映射
并行 (fan-out)     → 多条 add_edge, merge 等所有上游
动态 fan-out (Send)→ 返回 [Send("node", state)], 运行时才知道派几个
Checkpointer       → 每步存盘, 同一 thread_id 能恢复
interrupt          → 危险操作前暂停, 等 Command(resume=...) 恢复
Streaming 4 模式   → values/updates/messages/debug
Studio             → 可视化, 时间旅行, 编辑 prompt 重跑
```

## 关键心智

| 心智 | 一句话 |
|------|--------|
| 子图边界 | 主图和子图状态**按字段名自动映射** |
| 并行屏障 | `merge` 等所有上游跑完才执行 |
| Send 本质 | "派一个 worker 实例, 初始 state 是这个" |
| Checkpointer 必要性 | **没有 checkpointer 就没有 interrupt** |
| 时间旅行价值 | 调试神器, bug 不用复现, 回到出问题前一步 |
| 4 种 stream_mode | values 看整体 / updates 看增量 / messages 看 token / debug 看事件 |
