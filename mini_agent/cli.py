import sys
from pathlib import Path

# 支持直接运行: python cli.py
# 将包上级目录加入 path，使 mini_agent 成为可导入的包
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
from mini_agent.agent import MiniAgent
from mini_agent.budget import Budget
from mini_agent.trace import Trace
from mini_agent.approve import DANGEROUS

load_dotenv()

SYSTEM = """你是一个有用的助理。你可以：
1. 使用 calculator 工具做数学计算
2. 使用 read_file 工具读取文件
3. 使用 write_file 工具写入文件
4. 使用 run_shell 工具执行 shell 命令

规则：
1. 不知道答案就说不知道，不要瞎编。
2. 调工具前先告诉用户你要做什么。
3. 工具失败时换思路再试。
"""

def main():
    agent = MiniAgent(
        system=SYSTEM,
        dangerous=DANGEROUS,
        max_steps=20,
    )
    agent.trace.clear()

    print("Mini Agent 已启动（输入 quit 退出）")
    print("-" * 40)

    while True:
        try:
            user_input = input("\n你: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if user_input.lower() in ("quit", "exit", "q"):
            break
        if not user_input:
            continue

        print("\nAgent: ", end="", flush=True)
        try:
            agent.run_stream(user_input)
        except RuntimeError as e:
            print(f"\n[熔断] {e}")

    print(f"\n{agent.budget.report()}")

if __name__ == "__main__":
    main()
