import json
from dotenv import load_dotenv
from anthropic import Anthropic
from anthropic.types import MessageParam

load_dotenv()
client = Anthropic()

MODEL = "claude-sonnet-5-5"
SYSTEM = """You are ShopAssist, an online store's support assistant.
    Use the tools to look up orders and to start returns.
    The start_return tool checks the return policy; do not judge it by yourself.
    Answer in one or two sentences."""


ORDERS = {
    "ORD-1234567": {"item": "jacket", 
                    "status": "delivered", 
                    "delivered_days_ago": 20},
    "ORD-7654321":{"item": "lamp",
                   "status": "delivered",
                   "delivered_days_ago":45}
}

def lookup_order(order_id):
    # return ORDERS.get(order_id, {"error": "order not found"})
    order = ORDERS.get(order_id)
    if order is None:
        return {"found":False, "message": "No order with this ID."}
    return {"found":True,"order":order}


def start_return(order_id):
    order = ORDERS.get(order_id)
    if order is None:
        return {
            "isError": True,
            "errorCategory": "business",
            "isRetryable": False,
            "customerMessage": "No order was found with that ID.",
            "developerMessage": f"order_id={order_id} not in ORDERS",
        }
    if order["delivered_days_ago"] > 30:
        return {
            "isError": True,
            "errorCategory": "business",
            "isRetryable": False,
            "customerMessage": "This order is past the 30-day return window.",
            "developerMessage": f"delivered_days_ago={order['delivered_days_ago']} > 30",
        }
    return {"return_label": "RET-2048", "order_id": order_id}


# response= client.messages.create(
#     model=MODEL,
#     max_tokens=200,
#     output_config={"effort":"low"},
#     system=SYSTEM,
#     messages=[{"role":"user","content":""}],
# )

TOOL_FUNCTIONS = {"lookup_order": lookup_order, "start_return": start_return}

# print(TOOL_FUNCTIONS["lookup_order"]("ORD-12345678"))
# print(TOOL_FUNCTIONS["start_return"]("ORD-12345678"))



def handle(text):
    turn = 0
    MESSAGES: list[MessageParam] = [
        {
            "role": "user",
            "content": text,
        }
    ]
    while True:
        turn += 1
        response = client.messages.create(
            model=MODEL,
            max_tokens=500,
            output_config={"effort": "low"},
            system=SYSTEM,
            tools=[
                {
                    "name": "lookup_order",
                    "description": (
                        "Look up an order by its ID. "
                        "Returns the item, the status, and how many "
                        "days ago it was delivered."
                    ),
                    "input_schema": {
                        "type": "object",
                        "properties": {"order_id": {"type": "string"}},
                        "required": ["order_id"],
                    },
                },
                {
                    "name": "start_return",
                    "description": (
                        "Start a return for a delivered order that "
                        "is inside the 30-day window. Returns the "
                        "return label number."
                    ),
                    "input_schema": {
                        "type": "object",
                        "properties": {"order_id": {"type": "string"}},
                        "required": ["order_id"],
                    },
                },
            ],
            messages=MESSAGES,
        )

        print(f"turn {turn}: stop_reason = {response.stop_reason}")
        if response.stop_reason != "tool_use":
            break

        MESSAGES.append({"role": "assistant", "content": response.content})
        results = []
        for block in response.content:
            if block.type == "tool_use":
                print(f" run {block.name}({block.input})")
                output = TOOL_FUNCTIONS[block.name](**block.input)
                print(f" {block.name} -> {output} ")
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(output),
                        "is_error": bool(output.get("isError")),
                    }
                
                    )
                
        MESSAGES.append({"role": "user", "content": results})

    for block in response.content:
        if block.type == "text":
            print("ShopAssist:", block.text)

if __name__== "__main__":
    handle("Can I return my order ORD-999")
    handle("I want to return the lamp from order ORD-7654321")