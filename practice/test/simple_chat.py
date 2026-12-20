import json
from dotenv import load_dotenv
from anthropic import Anthropic
from anthropic.types import MessageParam


load_dotenv()

client = Anthropic()

MODEL= "claude-sonnet-5-5"
MAX_TOKENS = 200
SYSTEM = "You are a wrapper around claude sonnet model. So just answer the best you can."


MESSAGES: list[MessageParam] = []

while True:
    
    user_input = input("Enter text:")
    MESSAGES.append({"role":"user", "content":json.dumps(user_input)})
    response = client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        output_config = {"effort":"low"},
        messages=MESSAGES
        )

    for block in response.content:
        if block.type =="text":
            reply = block.text
            print(reply)
            MESSAGES.append({"role":"assistant","content":json.dumps(reply)})
    