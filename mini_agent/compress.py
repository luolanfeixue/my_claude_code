from anthropic import Anthropic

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

    return [{"role": "user", "content": f"[历史摘要]\n{text}"}] + recent
