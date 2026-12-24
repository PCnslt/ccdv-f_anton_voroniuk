from mcp.server import MCPServer
from claude_agent_sdk import tool
import asyncio

mcp = MCPServer("free_tools")

@tool("adding_tool","Add numbers.",{"args":{"type":list[float]}})
async def add_nums(args):
    result=0
    for num in args:
        result = result+num
    return {"content":[{"type":"text","text":f"{result}"}]}

if __name__=="__main__":
    mcp.run(transport="streamable-http",
            host="127.0.0.1",
            port=8080)