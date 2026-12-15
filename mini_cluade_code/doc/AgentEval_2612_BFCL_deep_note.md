# BFCL：从工具调用到 Agent 评测 — 精读卡

> 输入覆盖范围：PMLR canonical 全文（22 页，含附录指引）；摘要、§1 引言、§3 数据集、§4 评测方法、§5 结果与分析、§6 结论已逐节核对；Table 1 大表未逐行读（结论引用 §5.1/5.6 的文字总结）。
> 精读日期：2026-12-13

---

## 标题与链接

- **标题**：The Berkeley Function Calling Leaderboard (BFCL): From Tool Use to Agentic Evaluation of Large Language Models
- **作者**：Shishir G. Patil, Huanzhi Mao, Fanjia Yan, Charlie Cheng-Jie Ji, Vishnu Suresh, Ion Stoica, Joseph E. Gonzalez（UC Berkeley）
- **发表**：ICML 2025（42nd ICML，Vancouver；PMLR 267, pp. 48371–48392，2025-07）
- **链接**：[PMLR 页](https://proceedings.mlr.press/v267/patil25a.html) · [排行榜](https://gorilla.cs.berkeley.edu/leaderboard.html)
- **本地 PDF**：`AgentEval_2612_BFCL.pdf`（同目录）
- **注意**：本文**没有 arXiv 预印本**（标题/作者检索均未命中），canonical 版即 PMLR 版。另有 Berkeley 技术报告 EECS-2025-184（Fanjia Yan，2025-05）为扩展版。
- **版本关系**：论文明确说「排行榜当前迭代到 v4，本文把时间线折叠、汇总所有经验」。所以「BFCL V4」是排行榜版本，本文是它的学术参考。课程里讲的「V4 = 40% agentic + 30% multi-turn + …」是**排行榜的权重构成**；论文本身按**四个数据部分**组织（见下），两者不要混。

## 研究问题

函数调用（工具使用）是 Agent 的核心能力，但**没有标准评测基准**，卡在两件事：

1. **判定一次调用是否有效很难**——确定性验证通常要真的执行函数，大规模评测成本高。
2. **拿到多样、真实的函数很难**——已有基准的函数和 query 多是 LLM 编的，不反映真实用户。

已有工作的缺口：APIBench 只看功能正确性、忽略语义错误；ToolBench/ToolSandbox/Nexus 没覆盖并行调用等真实模式；多数只测单轮；TinyAgent 用占位变量代替真实执行输出，本质还是单轮。

## 核心方法

### 数据集：5,551 个 question-function-answer 对，四个部分

| 部分 | 内容 | 类别 | 评测方法 |
|---|---|---|---|
| Single-turn | GitHub 热门仓库的 Python/Java/JS 函数 + 可执行数学/物理函数 + 真实 API 包装（汇率、地理编码） | Simple / Multiple / Parallel / Parallel Multiple / **Irrelevance**（有工具但不该调） | AST + 执行 |
| Crowd-sourced | 64,517 条真实用户 query（2024-02-26~04-01 收集）精选 2,251 条；ROUGE-L+embedding 去重；人工最小编辑；15+ 语言 | 同单轮五类 | 仅 AST |
| Multi-turn | 自建 8 个领域的 API 代码库（含车辆控制），状态完全透明；人工标注 ground-truth 轨迹 | Base / **Missing Parameters**（识别缺关键参数）/ **Missing Functions**（识别无工具可用）/ Long Context | **状态 + 响应双检查**，每轮都过才算对 |
| Agentic | Web Search（DuckDuckGo 搜索+抓取，选「近期但稳定」的事实如 2024 TIME 年度人物，公平对待不同知识截止）；Memory（5 个领域：学业顾问/客服/医疗助手等）；SQL（JSON schema 定义 SELECT/INSERT/UPDATE/DELETE，可组合成嵌套查询） | 三类 | 专用 answer 字段严格 exact-match |

**Memory 类的设计值得细看**：模型先经历一段段逐渐透露用户事实的对话，每个领域块结束后记录 memory snapshot；评测时**清空聊天历史**、只给 snapshot，考察能否准确 retrieve/add/overwrite/delete 几分钟前（短期）或很多轮前（长期）的信息。

### 评测方法（本文最核心的贡献）

**① AST 子串匹配（单轮，免执行、可扩展到上千函数）**
把模型输出限制成 Python 可调用形式，用 `ast` 模块解析出函数名和参数。判定规则：**函数名精确匹配 + 每个参数值落在预定义的合法值集合内**（不要求参数精确相等）。论文用执行评测做对照，证明 AST 分数与执行分数**强相关**（Figure 3），所以 AST 是可靠的离线代理。

**② 执行响应匹配（单轮可执行子集）**
真的执行再比对：确定性输出 exact-match；时间敏感输出**同时执行** ground-truth 和模型调用再比；嵌套 list/dict 做结构匹配（长度+键存在）。

**③ 状态 + 响应双检查（多轮）——「基于状态评测」的出处**
- **State-Based**：每轮所有调用执行完后，比对**系统最终状态**与 ground-truth 状态。**多条不同的调用序列可以达成同一结果，只要最终状态对**（如文件建出来了、watchlist 里股票删掉了）。
- **Response-Based**：验证模型走了**必要的调用序列**（最小可行执行路径）。这对**只读请求**至关重要——比如查股价，必须确认模型真的调了查询函数，而不是**猜一个结果**。
- **关键互补**：状态检查**测不出只读函数有没有被真的调用**（get_zipcode_by_city 不改状态）。所以必须两个一起用：状态管「事办成没」，响应管「是不是真去办了而不是编的」。

**④ Exact-Match（agentic）**
只评专用 answer 字段，归一化（小写、去标点）后严格相等。防止「I am not sure because no relevant information was found」里碰巧含 "no" 被误判为答对。

**⑤ 数据污染检测**
对比单轮（早发布、静态）与 crowd-sourced（晚 6 个月发布）的 perplexity / Char-NLL。多数模型两者相当或后者更好 → 没有靠背题占便宜；**xLAM-7B 例外**（PPL 3.67→5.09）→ 被标记。crowd-sourced 因此充当「压力测试」。

## 实验结论

1. **单轮接近已解决**：头部模型在 single-turn / crowd-sourced / 幻觉检测上都很强；**多轮和 agentic 仍显著落后，记忆管理最差**。
2. **记忆类惨烈**：榜首 o1-2024-12-17 (FC) 也只有 **12%** 准确率。三种典型病：
   - **键组织不一致**：「用户是大四男 CS 专业」有的存一个键（user_profile），有的拆成 major/year/gender——拆分迅速耗尽键空间、要频繁合并、检索复杂。
   - **检索时幻觉键名**：KV 存储要精确匹配，正确做法是**先 list_keys 再 retrieve**，多数模型跳过列举直接猜键。
   - **一次失败就放弃**：误以为信息不存在，而不是去查有效键。
3. **多轮错误分类**（800 条）：
   - 确定性五类：Empty Turn Response（整轮不调用）、Instance State Mismatch（内部状态与真实状态不符）、Execution Response Mismatch、Force Termination（单轮步数过多被强停）、API Error。
   - LLM-as-judge 三类根因：**①没理解环境状态（最高频**：幻觉/假设错误状态、在错误目录操作、状态错位导致提前终止）②没理解用户请求（要排序给没排序、多步顺序错）③没理解函数文档。
4. **并行调用的演化与回退**：早期模型无 FC → 后来部分支持 → **o1 / claude-3.5-sonnet 的 FC 版反而回退甚至移除并行**。论文假设：真实场景调用常**链式依赖**前一个结果，逐个等结果反而更快更准；并行只对**无依赖**任务（如同时查 20 支股价）有收益。
5. **Prompt 模式 vs FC 模式**：prompting 解码问题约 3 倍于 FC（412.93 vs 182.5 / 4251 条）；但 FC 模型在 multiple 类别里调用次数错误更多（77.5 vs 21）。
6. **真实用户分布**（crowd-sourced vs 单轮）：真实用户**更多「多函数里选一个」、更少并行**；平均每条 3 个候选函数（最多 37）、每函数平均 4 个参数（最多 28）；多语言、多冗余信息。

## 对我们工作的启示（外呼 Agent / my_claude_code）

1. **我们的 Agent 正落在 BFCL 认定的弱区**：多轮 + 记忆 + 动态决策，不是已解决的单轮。评测要按多轮/agentic 设计，别只测单轮。
2. **评测脚本要补「响应检查」**：已写的 `eval_state_based.py` 只演示了状态检查。对**只读工具**（查订单、查库存）必须加响应/轨迹检查——确认 Agent **真的调了工具**而不是编造订单状态。这对催收/外呼是硬需求： bot 绝不能幻觉业务数据。
3. **记忆设计三条直接可用**：先 `list_memories` 再 `get_memory`（论文：先 list_keys 再 retrieve）；键组织要一致（别一会儿合并一会儿拆分）；检索失败要重试/查键，不要一次失败就断言「没有」。我们的 memory.py 已有 list_memories，应在 system prompt 里强制「先列后取」。
4. **环境状态是头号失败根因**：把流程状态（当前节点、已收集槽位）显式放进上下文，别让模型猜。这和我们排查过的「预路由 stay / 开场白重复」一类状态错位问题同源。
5. **Missing Parameters → 追问**：缺关键参数时应追问而不是猜（对应知识库里 Trajectory2Task 那篇「让工具调用智能体学会追问」）。
6. **Irrelevance → 拒调**：没有合适工具时不调（幻觉检测类）。
7. **并行要分依赖**：我们 tools.py 的 `partition_tool_calls`（只读并发、写串行）方向对；论文进一步提示**链式依赖的调用宁可串行**，别为了并行而并行。

## 阅读优先级判断

- **值得精读**：§4.4（状态+响应双检查）和 §5.6（记忆失败模式）——直接指导我们的评测与记忆设计。
- **可略读**：Table 1 大表（具体分数随排行榜更新，看 live 榜即可）、附录数据管线细节。
- **不必复现**：这是基准论文，无模型训练；价值在评测方法论，不在复现分数。
- **配套实践**：`~/code/ai-engineering-from-scratch/learning-artifacts/demo/eval_state_based.py`（状态检查最小演示，待补响应检查）。

## 关键术语

| 术语 | 含义 |
|---|---|
| AST 子串匹配 | 函数名精确 + 参数值在合法集合内，免执行的可扩展评测 |
| State-Based | 查执行后的真实世界状态，允许多条路径达成同一结果 |
| Response-Based | 查必要调用序列，防只读请求被「猜答案」蒙混 |
| Irrelevance / abstain | 有工具但不该调时，正确拒调 |
| Missing Parameters / Functions | 识别缺参数该追问 / 无工具该拒答 |
| Char-NLL / PPL 对比 | 用静态 vs 新采数据的语言建模指标差检测背题污染 |
