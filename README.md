# my_claude_code

一个从 0 到 1 还原类 Claude Code 智能体系统设计主脉络的教学仓库。

目标不是逐行复制任何生产仓库，而是把一个真正能工作的 agent 系统拆成 19 个章节，按依赖关系逐步重建出来。追求的是**设计主脉络高保真**，而不是外围实现细节 1:1。

## 学习主线

整套课程按四个阶段展开，每一步都建立在前一步之上：

**阶段 1 · 单 agent 主骨架（s01–s06）**
建立 `用户输入 → 模型思考 → 调工具 → 拿结果 → 继续思考 → 完成` 这条稳定主线。

**阶段 2 · 单 agent 控制面（s07–s11）**
在主骨架上长出权限、Hook、记忆、Prompt 组装与错误恢复。

**阶段 3 · 会话外工作状态（s12–s14）**
从临时清单升级成持久化任务系统、运行时槽位与定时调度。

**阶段 4 · 平台边界（s15–s19）**
进入多 agent 协作、自治认领、worktree 隔离执行与外部能力接入。

## 章节目录

| 章节 | 主题 |
|---|---|
| s00 | Architecture Overview（架构总览） |
| s00a | Query Control Plane（查询控制平面） |
| s00b | One Request Lifecycle（一次请求的完整生命周期） |
| s00c | Query Transition Model（查询转移模型） |
| s00d | Chapter Order Rationale（为什么是这个章节顺序） |
| s00e | Reference Module Map（参考仓库模块映射图） |
| s00f | 本仓库代码阅读顺序 |
| s01 | The Agent Loop（智能体循环） |
| s02 | Tool Use（工具使用） |
| s02a | Tool Control Plane（工具控制平面） |
| s02b | Tool Execution Runtime（工具执行运行时） |
| s03 | TodoWrite（会话内规划） |
| s04 | Subagents（子智能体） |
| s05 | Skills（按需知识加载） |
| s06 | Context Compact（上下文压缩） |
| s07 | Permission System（权限系统） |
| s08 | Hook System（Hook 系统） |
| s09 | Memory System（记忆系统） |
| s10 | System Prompt Construction（系统提示词构建） |
| s10a | Message & Prompt Pipeline（消息与提示词管道） |
| s11 | Error Recovery（错误恢复） |
| s12 | Task System（任务系统） |
| s13 | Background Tasks（后台任务） |
| s13a | Runtime Task Model（运行时任务模型） |
| s14 | Cron Scheduler（定时调度） |
| s15 | Agent Teams（智能体团队） |
| s16 | Team Protocols（团队协议） |
| s17 | Autonomous Agents（自治智能体） |
| s18 | Worktree + Task Isolation（Worktree 任务隔离） |
| s19 | MCP & Plugin System（MCP 与插件系统） |
| s19a | MCP Capability Layers（MCP 能力层地图） |

## 仓库结构

```
my_claude_code/
├── mini_cluade_code/       # 主项目目录
│   ├── doc/                # 架构文档（建议按章节顺序读）
│   ├── src/                # 整合后的 Python 实现（包名即 src）
│   │   ├── agent.py        # MiniAgent 主循环（整合 s01–s19）
│   │   ├── tools.py        # 工具注册表与执行面
│   │   ├── todo.py         # 会话内规划
│   │   ├── task.py         # 持久化任务系统
│   │   ├── background.py   # 后台任务槽位
│   │   ├── teammate.py     # 持久队友 actor
│   │   ├── protocol.py     # 团队协议
│   │   ├── autonomous.py   # 自治认领与恢复
│   │   ├── skill.py        # 技能发现与按需加载
│   │   ├── memory.py       # 长期记忆层
│   │   ├── prompt.py       # System Prompt 构建
│   │   ├── pipeline.py     # 消息与提示词管道
│   │   ├── recovery.py     # 错误恢复与续行
│   │   ├── hook.py         # Hook 系统
│   │   ├── approve.py      # 权限闸门
│   │   ├── budget.py       # Token/步数预算
│   │   ├── trace.py        # 追踪日志
│   │   ├── compress.py     # 上下文压缩
│   │   ├── context.py      # 工具执行上下文
│   │   ├── subagent.py     # 一次性子智能体
│   │   └── cli.py          # CLI 入口
│   ├── skills/            # SKILL.md 示例（code-review / git-workflow / mcp-builder）
│   └── test/              # 每章对应的测试与运行产物
├── mini_agent_loop/       # 渐进式 demo（v1 计算器 → v10 规划）
├── mini_tool_use/         # 工具使用 demo
├── mini_open_claw/        # OpenClaw 网关架构教学（s01-s10）
├── lang_graph_run/        # LangGraph 学习示例
└── .env                   # 本地环境变量（不入库）
```

## 快速开始

```bash
# 1. 安装依赖
pip install anthropic python-dotenv requests

# 2. 配置 API Key（在项目根目录创建 .env）
#    ANTHROPIC_API_KEY=your_key_here

# 3. 启动整合版 agent
<<<<<<< HEAD
python mini_cluade_code/src/cli.py

# 4. 跑某一章的渐进式 demo
python mini_agent_loop/v1_calculator.py
=======
python mini_agent/cli.py

# 4. 跑某一章的渐进式 demo
python demo_mini_agent/v1_calculator.py
>>>>>>> a38e0be (Initial commit: mini Claude Code-style agent teaching project)
```

## 推荐学习动作

每一章都建议走完这个循环：

1. 先读这一章正文（`doc/sXX-*.md`）
2. 再读相关桥接资料
3. 打开对应实现或 demo
4. 按「状态 → 工具 → 主推进函数 → CLI 入口」的顺序看
5. 跑一次这章的 demo
6. 自己从空目录重写一个最小版本

## 一句话记住

**最好的教学顺序，不是源码文件出现的顺序，而是一个初学实现者真正能顺着依赖关系把系统重建出来的顺序。**
