import json, time, math
import asyncio
from dotenv import load_dotenv
from anthropic import Anthropic
from claude_agent_sdk import (query, 
                              ClaudeSDKClient, 
                              ClaudeAgentOptions, 
                              AssistantMessage, 
                              TextBlock,
                              tool,
                              create_sdk_mcp_server
)
load_dotenv()

MODEL= "claude-sonnet-5-5"


@tool("add_2_nums", "Add 2 numbers given in parameter", {"num1":{"type":float},"num2":{"type":float}})
async def add_nums(args):
    print("== Inside add_num function ==========")
    result =  float(args["num1"]) + float(args["num2"])
    print("Sum is: ", result)
    return {"content": [{"type": "text", "text": str(result)}]} 

math_server = create_sdk_mcp_server(
    name="math-tools",
    version="1.0.0",
    tools=[add_nums]
)

async def ask_agent_with_query(message):
    
    async for msg in query(
        prompt=f"{message}",
        options=ClaudeAgentOptions(
            system_prompt="Answer in 1 or 2 sentences",
            mcp_servers={"math":math_server}
        )
    ):
        if isinstance(msg,AssistantMessage):
            for block in msg.content:
                if isinstance(block,TextBlock):
                    print(block.text)
            


async def ask_claude_sdk_client(client, message):
    
        await client.query(message)
        
        async for msg in client.receive_response():
            if isinstance(msg,AssistantMessage):
                for block in msg.content:
                    if isinstance(block,TextBlock):
                        print(block.text)
                    
    

async def main():
    # await ask_agent_with_query("What's the capital of Belgium?")
    # time.sleep(5)
    # await ask_agent_with_query("what countries surround it??")
    
    async with ClaudeSDKClient(
        options=ClaudeAgentOptions(model="claude-sonnet-5-5",
                                   system_prompt="Always answer in 1 or 2 sentences.",
                                   max_turns=10,
                                   mcp_servers={"math":math_server},
                                   allowed_tools=["mcp__math__add_2_nums"])
        ) as client:
        await ask_claude_sdk_client(client, "What's the capital of Belgium?")
        await ask_claude_sdk_client(client, "what countries surround it??")
        await ask_claude_sdk_client(client, "Add 4 and 5")
        
if __name__=="__main__":
    asyncio.run(main())