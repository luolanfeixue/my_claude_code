class Budget:
    def __init__(self, max_steps=20, max_cost_usd=1.0):
        self.steps = 0
        self.cost = 0.0
        self.max_steps = max_steps
        self.max_cost = max_cost_usd

    def add(self, usage):
        self.steps += 1
        # deepseek-v4-flash 价格示例（按实际定价调整）
        self.cost += (usage.input_tokens * 0.001 + usage.output_tokens * 0.002) / 1000
        if self.steps >= self.max_steps:
            raise RuntimeError(f"超步数限制 {self.max_steps}")
        if self.cost >= self.max_cost:
            raise RuntimeError(f"超预算 ${self.cost:.4f}（上限 ${self.max_cost:.2f}）")

    def report(self):
        return f"Steps: {self.steps}, Cost: ${self.cost:.4f}"
