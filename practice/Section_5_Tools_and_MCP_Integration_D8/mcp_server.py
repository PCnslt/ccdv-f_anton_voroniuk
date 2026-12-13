import json
from mcp.server import MCPServer
from pathlib import Path
import sys

TRACE_FILE = Path(__file__).resolve().parent / ".trace" / "trace.json"

server = MCPServer("shopassist")

ORDERS = {
    "ORD-1234567": {"item": "jacket", 
                    "status": "delivered", 
                    "delivered_days_ago": 20},
    "ORD-7654321":{"item": "lamp",
                   "status": "delivered",
                   "delivered_days_ago":45}
}


def log(tool, order_id):
    TRACE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with TRACE_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"event": "tool", "tool": tool, "order_id": order_id}) + "\n")

        

@server.tool()
def lookup_order(order_id:str) ->dict:
    """
    Look up an order by its ID (for example ORD-1234567). Returns the item,
    the status and how many days ago it was delivered.
    """
    log("lookup_order",order_id)
    
    order = ORDERS.get(order_id)
    if order is None:
        return {"found":False, "message": "No order with this ID."}
    return {"found":True, "order": order}

@server.tool()
def start_return(order_id) -> dict:
    """
    Start a return for a delivered order inside the 30-day window.
    Returns the return label number.
    """
    log("start_return", order_id)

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


if __name__ == "__main__":
    # transport = "streamable-http" if "--http" in sys.argv else "stdio"
    server.run(transport="streamable-http")
    

# """
# - claude mcp add shopassist -- python mcp_server.py

# - claude mcp get shopassist

# - claude -p "What is the status of the order ORD-1234567? Answer in one sentence" \
#   --tools "" \
#   --allowedTools "mcp__shopassist__lookup_order"

# - claude -p "Call start_return for lamp, and tell me exactly what the tool answered." --tools "" --allowedTools mcp__shopassist__start_return

# """