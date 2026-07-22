"""W03 §八 实例 2：条件分支（classify → refund/tech/faq）。

纯状态机，无 LLM。跑：python 03_conditional_branch.py
"""
from typing import TypedDict
from langgraph.graph import StateGraph, START, END


class State(TypedDict):
    msg: str
    label: str


def classify(s):
    if "退款" in s["msg"]:
        return {"label": "refund"}
    if "技术" in s["msg"]:
        return {"label": "tech"}
    return {"label": "faq"}


def refund(s):
    return {"msg": "已转给退款专员"}


def tech(s):
    return {"msg": "已转给技术专员"}


def faq(s):
    return {"msg": "FAQ: 请查官网"}


def route(s):
    return s["label"]  # 返回字符串决定走哪条


g = StateGraph(State)
g.add_node("classify", classify)
g.add_node("refund", refund)
g.add_node("tech", tech)
g.add_node("faq", faq)

g.add_edge(START, "classify")
g.add_conditional_edges("classify", route,
                        {"refund": "refund", "tech": "tech", "faq": "faq"})
for n in ["refund", "tech", "faq"]:
    g.add_edge(n, END)
app = g.compile()

if __name__ == "__main__":
    print(app.invoke({"msg": "我要退款", "label": ""}))



# - invoke({"msg": "我要退款", "label": ""}) 
# → state = {msg:"我要退款", label:""}
# - 走 START → classify ：classify 看到 "退款"，返回 {label:"refund"} ，state 更新为 {msg:"我要退款", label:"refund"}
# - 走 classify → refund （由 route 返回 "refund" 决定）
# - refund 节点返回 {msg:"已转给退款专员"} ，state 更新为 {msg:"已转给退款专员", label:"refund"}
# - 走 refund → END ，最终输出就是 {msg:"已转给退款专员", label:"refund"}
