import json
from dotenv import load_dotenv
from anthropic import Anthropic
from anthropic.types import MessageParam, ToolResultBlockParam

load_dotenv()
client = Anthropic()

MODEL = "claude-sonnet-5-5"
FUNCTIONS = {}

def make_tool(name, description, fields):
    return {
        "name": name,
        "description": description,
        "input_schema": {
            "type": "object",
            "required": list(fields),
            "properties": fields,
        },
    }

def tool1(isTrue: bool):
    if isTrue:
        print("It's true..")
        return True
    return False

FUNCTIONS["tool1"] = tool1

TOOLS = [
    make_tool(
        "tool1",
        "Returns true or false based on the boolean input.",
        {"isTrue": {"type": "boolean"}},
    )
]

def run_agent(name, system, tools, task):
    messages: list[MessageParam] = [{"role": "user", "content": task}]

    while True:
        response = client.messages.create(
            model=MODEL,
            max_tokens=300,
            system=system,
            output_config={"effort": "low"},
            messages=messages,
            tools=tools,
        )

        if response.stop_reason != "tool_use":
            break

        messages.append({"role": "assistant", "content": response.content})

        results: list[ToolResultBlockParam] = []
        for block in response.content:
            if block.type == "tool_use":
                output = FUNCTIONS[block.name](**block.input)
                results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": json.dumps(output),
                })

        messages.append({"role": "user", "content": results})

    for block in response.content:
        if block.type == "text":
            return block.text
