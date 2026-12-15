# Agent 记忆 — 知识卡（14·07）

> 课程：ai-engineering-from-scratch · `phases/14-agent-engineering/07-memory-virtual-context-memgpt`
> 学习日期：2026-12-13
> 实践：给 my_claude_code 的 memory.py 加 search(query, top_k) + 引用字段 session_id/turn_id，新增 5 测试，全量 97 过 / 1 既有败

---

## 1. 一句话主旨

窗口有限，对话/文档/工具轨迹无限。解法是把**操作系统虚拟内存**搬过来：主上下文=RAM、外部存储=磁盘、记忆工具=换入换出。MemGPT（Packer 等，arXiv:2310.08560）命名了这个模式，2026 几乎所有生产记忆系统都是它的变体。

## 2. 窗口大 ≠ 有记忆：三种失败

1. **溢出**：多轮/长文档/工具密集轨迹超窗口，截断点之后全没。
2. **稀释**：窗口内塞无关上下文稀释注意力（接 11·05 lost-in-the-middle）。
3. **持久**：新会话窗口是空的，没有外部记忆就说不出「记得你上次……」。

**更大窗口治标不治本**：只缓解溢出，治不了稀释和持久。Mem0 2025 实测：128k 窗口基线仍漏长程事实，而 **4k 窗口 + 外部记忆**的 Agent 反而抓住——因为外部记忆按需检索相关事实（高信噪比）且跨会话持久。关键不是容量，是「按需换入相关 + 持久」。

## 3. OS 类比

| 操作系统 | MemGPT | 2026 生产对应 |
|---|---|---|
| RAM | 主上下文（prompt） | 模型上下文窗口 |
| 磁盘 | 外部上下文 | 向量库 / KV / 图存储 |
| 缺页中断 | 记忆工具调用 | memory.search/read/write |
| 内核 | Agent 控制循环 | 带记忆工具的 ReAct 循环 |

## 4. 两层 + 中断模式 + 五工具

- **主上下文**：固定大小 prompt，装当前任务，模型永远可见。
- **外部上下文**：无界、可搜索，相关时读、产生事实时写。

**中断模式**：对话中途 Agent 调记忆工具 → 运行时执行 → 结果作为新 observation 拼进下一轮。等同 Unix `read()`：阻塞、返回字节、继续。

五个标准工具：
- `core_memory_append(section, text)`：往 prompt 常驻命名段写。
- `core_memory_replace(section, old, new)`：编辑常驻段。
- `archival_memory_insert(text)`：写外部可搜索存储。
- `archival_memory_search(query, top_k)`：从外部检索。
- `conversation_search(query)`：翻过去轮次。

## 5. 四种记忆类型（分页解决容量，不决定存什么）

| 类型 | 回答什么 | 代表实现 |
|---|---|---|
| 工作记忆 | 现在什么重要 | MemGPT/Letta（prompt 内换入换出） |
| 情景记忆 | 发生过什么 | Zep（时序知识图谱，事实带有效区间） |
| 语义记忆 | 什么是真的 | Mem0（抽取+去重+更新，向量/KV/图融合） |
| 程序记忆 | 怎么做 | LangMem（后台抽取事实+行为规则） |

## 6. 记忆本身会出的三个问题

- **记忆腐烂**：写比读快，检索被过时事实淹没。修：定期合并（Letta sleep-time）、显式失效（Mem0 冲突检测）。
- **记忆投毒**：外部记忆是被检索文本，攻击者内容存进记忆笔记，下会话又被吃回去——14·27 提示注入的「跨时间版」。
- **引用丢失**：记得「用户让我发 X」但说不出哪轮。修：每条 archival 写入带 session_id/turn_id/source。

## 7. MemGPT → Letta 演进

2024-09 MemGPT 变成 Letta：三层（core/recall/archival）替两层、原生推理替 send_message/heartbeat、sleep-time agent 异步做记忆工作。MemGPT 论文仍是 2026 的基础，无论生产跑 Letta/Mem0/自定义两层。

## 8. 实践记录：给 memory.py 加 search + 引用字段

**`src/memory.py`**：
- 新增 `search(query, top_k=3)`：复用 `context_engine.score_relevance` 对 name+description+body 打分，取 score>0 的 top_k 按分排序，结果带 score + 引用字段。补上原来「只能按精确 name 查（get）」的缺口。
- `save(...)` 新增可选 `session_id="s0"` / `turn_id=0`，写进 frontmatter 落盘；加载归一（turn_id 转 int），旧文件无字段给默认值（向后兼容）；get/list/search 结果都带引用。
- **刻意未加新 agent 工具**（search_memory）：会让工具数 33→34，破坏 context_engine 断言 33 的测试。暴露成工具是可选下一步（加 MEMORY_TOOLS + TOOL_CATEGORIES + 改计数断言）。

**测试**：新增 test_s09_memory_search.py 5 个（相关性搜索/中文+top_k/引用写入落盘重载搜索/旧格式兼容/4参数旧调用兼容）。全量 97 过 / 1 既有败（test_integration 清理 bug，无关）。工具数仍 33。改动未提交。

**对照原状**：memory.py 原是长期语义存储（save/get/list/delete + render_section 注入系统提示），相当于 archival+core 雏形；缺 search/conversation_search/core 段编辑/引用。这次补了 search + 引用。

## 9. 自测（4 题，含答案）

1. **OS 类比对应**：RAM=主上下文（prompt，固定大小、模型永远可见）；磁盘=外部存储（无界可搜索，向量/KV/图）；缺页中断=记忆工具调用（Agent 调 memory.search/read/write，运行时执行、结果拼回下一轮）；内核=Agent 控制循环（带记忆工具的 ReAct）。
2. **为什么更大窗口治不了记忆**：三失败是溢出/稀释/持久，大窗口只缓解溢出，治不了稀释（注意力被无关内容分散）和持久（新会话窗口空）。Mem0 实测 128k 基线仍漏长程事实，4k+外部记忆反而抓住——因为按需检索相关事实（高信噪比）且跨会话持久。关键是「按需换入相关+持久」，不是容量。
3. **memory.py 缺哪几个工具，最该先补哪个**：五工具中缺 archival_memory_search、conversation_search、core_memory_append/replace（save≈insert，get 是精确取非搜索）。最该先补 search——BFCL 发现模型不先列键就猜键名导致检索失败，有了相关性搜索不必知道精确 name 也能找到事实，get 只能精确查是最大缺口。（本次已补 search。）
4. **记忆投毒与 14·27 的关系及防范**：记忆投毒是间接提示注入的「跨时间版」——攻击者内容被存进外部记忆，下会话检索时又被吃回去，同一种 Greshake 攻击在时间维度重放。防：① 检索到的记忆当不可信文本，扫描指令形状文本标记 untrusted；② 写入校验来源/引用，拒不可信来源；③ 检索后过滤/隔离指令性内容，不让它覆盖系统指令；④ 定期合并/失效检测。引用字段帮助溯源。

## 10. 关键术语

| 术语 | 含义 |
|---|---|
| 虚拟上下文 | 主（prompt）+ 外部（可搜索）两层，换入换出 |
| 主上下文 / 工作记忆 | prompt，固定大小、永远可见 |
| archival 记忆 | 外部可搜索持久存储，按需检索 |
| core 记忆 | 钉在主上下文里的命名常驻段 |
| 中断 | Agent 暂停、运行时取数、结果拼回下一轮（记忆缺页） |
| 记忆腐烂 | 旧写入淹没检索，靠合并治理 |
| 记忆投毒 | 攻击者内容存成记忆，回忆时再注入 |

## 下一课

主干下一节：**14·26 Failure Modes（Agent 为什么会坏，60 分钟）**。记忆深挖 14·08（Letta 三层/sleep-time）、14·09（Mem0 混合存储）在阶段二第 3 周。
