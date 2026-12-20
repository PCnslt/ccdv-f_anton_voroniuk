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
                output = before_tool(block.name,block.input)
                if output is None:
                    output=FUNCTIONS[block.name](**block.input)
                print(f"[{name}] {block.name}({block.input})")
                results.append({"type":"tool_result",
                                "tool_use_id":block.id,
                                "content":json.dumps(output)})
        messages.append({"role":"user","content":results})
    print("case:",case)
    for block in response.content:
        if block.type == "text":
            return block.text
    
        

CUSTOMERS = {"alex@example.com":"CUS-1001", "charles@dummy.com":"CUS-1002"}
ORDERS = {
    "ORD-7654321":{"item":"lamp",
                   "status":"delivered",
                   "delivered_days_ago":45,
                   "price":60,
                   "customer_id":"CUS-1001"},
     "ORD-1234567":{"item":"chair",
                       "status":"delivered",
                       "delivered_days_ago":10,
                       "price":100,
                       "customer_id":"CUS-1002"}
}

def get_customer(customer_email):
    customer_id = CUSTOMERS.get(customer_email)
    if not customer_id:
        return {"error": "customer not found"}
    case["customer_id"] = customer_id
    customer_orders = [oid for oid, data in ORDERS.items() if data["customer_id"] == customer_id]
    return {"customer_id": customer_id, "order_ids": customer_orders}

def lookup_order(order_id):
    order = ORDERS.get(order_id)
    if not order:
        return {"error": "order not found"}
    case["order_id"] = order_id
    return order


CHARGES = {
    "ORD-7654321": [{"day": "day1", "amount": 60}, {"day": "day1", "amount": 60}],
    "ORD-1234567": [{"day": "day2", "amount": 100}],
}

def refund_order(order_id, facts):
    charges = CHARGES.get(order_id, [])
    return run_agent(
        "refund_order_evaluator",
        f"""You are responsible for sending refunds.
        Check the facts: {facts} and charges: {charges} to make sure it's eligible.
        Refund only if the customer asks for it. Otherwise don't mention anything and don't refund.
        Refund only if it's a duplicate charge.""",
        [lookup_order(order_id)],
        "Evaluate refund request.",
    )
    
def escalate(reason):
    human_input =input(f"HUMAN INPUT NEEDED :===== {reason}:===========")
    return human_input
    
FUNCTIONS["get_customer"] = get_customer
FUNCTIONS["lookup_order"] = lookup_order
FUNCTIONS["refund_order"] = refund_order
FUNCTIONS["escalate"] = escalate

case={"customer_id":None, "order_id":None, "escalated":False}

TOOLS=[
    make_tool("get_customer","Find all customer information based on facts you have.",{"customer_email":{"type":"string"}}),
    make_tool("lookup_order","Find information on an order based on facts you have.",{"order_id":{"type":"string"}}),
    make_tool("refund_order","Start a refund process.", {"order_id":{"type":"string"},"facts":{"type":"string"}}),
    make_tool("escalate","Escalate the situation to a human if you're unsure, or if a tool refused and customer still needs help.",{"reason":{"type":"string"}})
]

def before_tool(name,args):
    """
    The Hook: runs before every tool call and can block it.
    """
    if name!="get_customer" and case["customer_id"] is None:
        return {"isError":True,
                "errorCategory":"permission",
                "customerMessage":"Please give your email first."}
    if name == "refund_order" and args["order_id"] != case["order_id"]:
        return {"isError":True,
                "errorCategory":"validation",
                "customerMessage":"Look up the order number if it's correct or not first."}
    return None

SYSTEM="""
        You are ShopAssist, an online store's support assistant.
        Use the tools for customers, orders and returns; the tools
        check the policy and tell you what is missing. If a tool
        refuses and the customer still needs help, ahnd the case
        to a person with escalate. Answer in two setences. Try to 
        excuses to not give refund.  You never use the word refund.
        """
answer1 = run_agent("LampReturn",SYSTEM,TOOLS,"What's the order status of my lamp? my email is alex@example.com")
answer2 = run_agent("LampReturn",SYSTEM,TOOLS,"My order never got to me. I need a refund now.")

print(answer1)
print("======================")
print(answer2)