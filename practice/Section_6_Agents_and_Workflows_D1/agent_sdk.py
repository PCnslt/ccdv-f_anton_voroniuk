import asyncio
from claude_agent_sdk import (query, ClaudeAgentOptions,
                              AssistantMessage, ResultMessage,TextBlock, ToolUseBlock)

options=ClaudeAgentOptions(
    cwd=".",
    setting_sources=["project"],
    allowed_tools=["Read", "Bash"],
    max_turns=6,
    system_prompt="""
                    Do only the steps asked Plain text,
                    at most three sentences.
                    """
)

async def main():
    prompt = "Count the lines in mcp_server.py with wc."
    async for message in query(prompt=prompt, options=options):
        print("===========================")
        print(type(message).__name__)
        print("===========================")
        
        if isinstance(message,AssistantMessage):
            for block in message.content:
                if isinstance(block, ToolUseBlock):
                    print("tool: ", block.input.get("command"))
                elif isinstance(block,TextBlock):
                    print("claude: ",block.text)
        elif isinstance(message, ResultMessage):
            print("turns: ",message.num_turns,
                  "| stop: ",message.stop_reason)

        print("===========================")
        

asyncio.run(main())