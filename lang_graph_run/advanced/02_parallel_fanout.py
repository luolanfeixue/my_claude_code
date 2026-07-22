"""W04 §二 并行节点（fan-out / fan-in）。

只要从一个节点连出多条边到不同节点，它们就并行执行。
merge 节点只会等所有上游都跑完才执行（同步屏障）。

跑：python advanced/02_parallel_fanout.py
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import time
from typing import TypedDict, Annotated
from operator import or_
from langgraph.graph import StateGraph, START, END


class State(TypedDict):
    text: str
    # 并行节点都会写 translations, 需要 reducer 合并
    # 教学版用 or_ (= {**a, **b} for dict, 后写覆盖先写)
    translations: Annotated[dict[str, str], or_]


def split_node(s: State) -> dict:
    return {"text": s["text"]}


def translate_en(s: State) -> dict:
    time.sleep(0.3)  # 模拟网络/翻译耗时
    return {"translations": {"en": f"[en] {s['text']}"}}


def translate_jp(s: State) -> dict:
    time.sleep(0.3)
    return {"translations": {"jp": f"[jp] {s['text']}"}}


def translate_es(s: State) -> dict:
    time.sleep(0.3)
    return {"translations": {"es": f"[es] {s['text']}"}}


def merge_node(s: State) -> dict:
    # 三个 translate 并行跑完才到这里
    return {"text": " | ".join(s["translations"].values())}


g = StateGraph(State)
g.add_node("split", split_node)
g.add_node("translate_en", translate_en)
g.add_node("translate_jp", translate_jp)
g.add_node("translate_es", translate_es)
g.add_node("merge", merge_node)

# fan-out: 1 -> 3
g.add_edge(START, "split")
g.add_edge("split", "translate_en")
g.add_edge("split", "translate_jp")
g.add_edge("split", "translate_es")
# fan-in: 3 -> 1
g.add_edge("translate_en", "merge")
g.add_edge("translate_jp", "merge")
g.add_edge("translate_es", "merge")
g.add_edge("merge", END)

app = g.compile()


if __name__ == "__main__":
    t0 = time.time()
    r = app.invoke({"text": "Hello World", "translations": {}})
    elapsed = time.time() - t0
    print(r["text"])
    print(f"\n总耗时: {elapsed:.2f}s （3 个 translate 并行 ≈ 0.3s, 而不是串行 ≈ 0.9s）")
