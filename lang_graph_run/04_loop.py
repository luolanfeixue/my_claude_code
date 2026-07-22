"""W03 §九 实例 3：循环（条件边回到自己）。

纯状态机，无 LLM。跑：python 04_loop.py  →  {'n': 5, 'log': [0,1,2,3,4]}
"""
from typing import TypedDict
from langgraph.graph import StateGraph, START, END


class State(TypedDict):
    n: int
    log: list
    msg: str



def step(s):
    return {"n": s["n"] + 1, "log": s["log"] + [s["n"]]}


def cont(s):
    return "loop" if s["n"] < 5 else "done"


g = StateGraph[State, None, State, State](State)    
g.add_node("step", step)
g.add_edge(START, "step")
g.add_conditional_edges("step", cont, {"loop": "step", "done": END})
app = g.compile()

if __name__ == "__main__":
    print(app.invoke({"n": 0, "log": [], "msg": "aa"}))
    # {'n': 5, 'log': [0, 1, 2, 3, 4]}
