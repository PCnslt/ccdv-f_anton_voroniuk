import json
from dotenv import load_dotenv
from anthropic import Anthropic
from anthropic.types import MessageParam

load_dotenv()
client= Anthropic()

MODEL="claude-sonnet-5-5"

FUNCTIONS={}

def make_tool(name, description, fields):
    return{
        "name":name,
        "description":description,
        "input_schema":{
            "type": "object",
            "properties":fields,
            "required":list(fields)
        }
    }
# print(make_tool("lookup_order", "Look up an order by it's ID.",{"order_id":{"type":"string"}}))

def run_agent(name,system,tools,task):
    messages: list[MessageParam] = [{"role":"user","content":task}]
    while True:
        response=client.messages.create(
            model=MODEL,
            max_tokens=600,
            output_config={"effort":"low"},
            system=system,
            tools=tools,
            messages=messages

            
        )
        if response.stop_reason != "tool_use":
            break
        messages.append({"role":"assistant","content":response.content})
        
        results=[]
        for block in response.content:
            if block.type == "tool_use":
                output = FUNCTIONS[block.name](**block.input)
                print(f"[{name}] {block.name}({block.input})")
                results.append({"type":"tool_result",
                                "tool_use_id":block.id,
                                "content":json.dumps(output)})
        messages.append({"role":"user","content":results})
    for block in response.content:
        if block.type == "text":
            return block.text
        

ORDERS = {
    "ORD-7654321":{"item":"lamp",
                   "status":"delivered",
                   "delivered_days_ago":45,
                   "price":60}
}

def lookup_order(order_id):
    return ORDERS.get(order_id, {"error":"order not found"})

FUNCTIONS["lookup_order"] = lookup_order

# print(make_tool("lookup_order", "Look up an order by it's ID.",{"order_id":{"type":"string"}}))
ORDER_TOOLS=[
    make_tool("lookup_order", "Look up an order by it's ID.",{"order_id":{"type":"string"}})
]


def order_agent(order_id):
    return run_agent(
        "order",
        """You check orders, Report the item, status and delivery age
        in 1 setence.""",
        ORDER_TOOLS,
        f"Check order {order_id}."
    )
    
# print(order_agent("ORD-7654321"))

CHARGES = {}