"""LangGraph W03 示例共享配置。

仓库其它部分（mini_agent_loop/）都用 DashScope 的 Anthropic 兼容接口 + deepseek-v4-flash，
这里保持一致，示例才能真跑通。.env 里放 ANTHROPIC_API_KEY（值为 DashScope key）。

文档原文用的是 claude-sonnet-4-5 + 官方 api.anthropic.com，但那需要真正的 Anthropic key；
本仓库统一走 DashScope，故 model=deepseek-v4-flash + base_url=DashScope。
"""
import os
from dotenv import load_dotenv
from langchain_anthropic import ChatAnthropic

load_dotenv()

MODEL = "deepseek-v4-flash"
BASE_URL = "https://dashscope.aliyuncs.com/apps/anthropic"


def make_llm(**kwargs):
    """返回连到 DashScope 的 ChatAnthropic。thinking 关掉（DashScope 端点要 disabled）。"""
    return ChatAnthropic(
        model=MODEL,
        base_url=BASE_URL,
        api_key=os.getenv("ANTHROPIC_API_KEY"),
        thinking={"type": "disabled"},
        **kwargs,
    )
