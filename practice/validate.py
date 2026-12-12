import json
from dotenv import load_dotenv
from anthropic import Anthropic

load_dotenv()
client = Anthropic()

MODEL = "claude-sonnet-5-5"

SCHEMA = {
    "type":"object",
    "properties":{
        "order_id":{"type":["string","null"],
                    "description": "null if there is no order_id or order number."},
        "item":{"type":"string"},
        "reason":{"type":"string",
                  "enum":["too_small", "too_big", "damaged", "other"]}
        },
    "required":["order_id", "item", "reason"],
    "additionalProperties": False
}

EMAILS=["I want to return my blue jeans which has holes in it. order 1893?",
        "Can i return my jacket which is too big?",
        "What happened to my ORD-321 i want to refund it's brooken?",
        "The head phones from the order 1234 stopped working and i want to return it."]

# def extract(email):
#     with client.messages.stream(
#         model=MODEL, 
#         max_tokens=200, 
#         output_config={"effort":"low",
#                        "format":{"type":"json_schema", 
#                                  "schema":SCHEMA}}, 
#         system="", 
#         messages=[{"role":"user", "content":email}],
#         ) as stream:
#         stream.until_done()
#         final_message = stream.get_final_message()
#     # for block in final_message.content:
#     #     if block.type=="text":
#     #         response= json.loads(block.text)
#     #     else:
#     #         response={}
#     response = next(block.text for block in final_message.content if block.type=="text")
#     return json.loads(response)
            

def extract(email):
    prompt=(f"""
            Extract the return request from this customer email {email}
            """)
    messages=[{"role":"user", "content":prompt}]
    for attempt in [1,2,3]:
        text = ask_claude(messages)
        if json.loads(text.content[0].text):
            data= text.content[0]
        else:
            data= {}
        order_id = data["order_id"]
        if is_valid_order_id(order_id):
            return data
        error = order_id + " is not a valid order ID"
        print (" attempt ", attempt, " rejected: ", error)
        messages.append({"role":"assistant", "content": str(text)})
        feedback = error + ". Fix it, or use null."
        messages.append({"role":"user", "content":str(feedback)})
    return None
    
def ask_claude(messages):
    with client.messages.stream(
        model=MODEL, 
        max_tokens=200, 
        output_config={"effort":"low",
                       "format":{"type":"json_schema", "schema":SCHEMA}}, 
        system="", 
        messages=messages,
        ) as stream:
        response = stream.get_final_message()
        return response
    
def is_valid_order_id(order_id):
    if order_id is None:
        return True
    elif "ORD-" in order_id and len(order_id)==7:
        return True
    else:
        return False
    
if __name__=="__main__":
    
    for email in EMAILS:
        print("==================")
        value = extract(email)
        print(value)
        # if not is_valid_order_id(value["order_id"]):
        #     print({"rejected":value["order_id"]})