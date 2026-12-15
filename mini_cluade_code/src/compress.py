from anthropic import Anthropic

from .injection_guard import tag_message

def compress_if_long(client, model, messages, threshold=80_000):
    tokens = client.messages.count_tokens(model=model, messages=messages).input_tokens
    if tokens < threshold:
        return messages

    cut = int(len(messages) * 0.8)
    early, recent = messages[:cut], messages[cut:]

    summary = client.messages.create(
        model=model, max_tokens=2048,
        messages=[{"role": "user",
                   "content": f"用 500 字总结以下对话历史：\n{early}"}],
        thinking={"type": "disabled"}
    )
    text = next(b.text for b in summary.content if b.type == "text")

    # 14·27: 摘要由历史 (可能含检索内容) 生成, 标为 summary, 属于不可信来源
    return [tag_message({"role": "user", "content": f"[历史摘要]\n{text}"}, "summary")] + recent
