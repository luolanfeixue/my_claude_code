
from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

client = Anthropic(base_url="https://dashscope.aliyuncs.com/apps/anthropic")


def calculator(operation, operand1, operand2):
    if operation == "add":
        return operand1 + operand2
    elif operation == "subtract":
        return operand1 - operand2
    elif operation == "multiply":
        return operand1 * operand2
    elif operation == "divide":
        if operand2 == 0:
            raise ValueError("Cannot divide by zero.")
        return operand1 / operand2
    else:
        raise ValueError(f"Unsupported operation: {operation}")

calculator_tool = {
    "name": "calculator",
    "description": "A simple calculator that performs basic arithmetic operations.",
    "input_schema": {
        "type": "object",
        "properties": {
            "operation": {
                "type": "string",
                "enum": ["add", "subtract", "multiply", "divide"],
                "description": "The arithmetic operation to perform."
            },
            "operand1": {
                "type": "number",
                "description": "The first operand."
            },
            "operand2": {
                "type": "number",
                "description": "The second operand."
            }
        },
        "required": ["operation", "operand1", "operand2"]
    }
}

def run_prompt(user_prompt):
    messages = [{"role": "user", "content":user_prompt}]
    # A relatively simple math problem
    response = client.messages.create(
        model="deepseek-v4-flash",
        system= "You are a helpful assistant. You have access to tools, but only use them when necessary. If a tool is not required, respond as normal.",
        messages=messages,
        max_tokens=400,
        tools=[calculator_tool]
    )
    # Extract the text block (skip thinking blocks)

    if response.stop_reason == "tool_use":
        last_block = response.content[-1]
        if last_block.type == "tool_use":
            tool_name = last_block.name
            tool_inputs = last_block.input
            print(tool_name)
            print(tool_inputs)
            # Call the tool function
            result = calculator(tool_inputs["operation"], tool_inputs["operand1"], tool_inputs["operand2"])
            print(result)
    elif response.stop_reason == "end_turn":
        for block in response.content:
            if block.type == "text":
                print(block.text)

run_prompt("Multiply 1984135 by 9343116. Only respond with the result")
run_prompt("I had 23 chickens but 2 flew away.  How many are left?")
run_prompt("What is the capital of France?")