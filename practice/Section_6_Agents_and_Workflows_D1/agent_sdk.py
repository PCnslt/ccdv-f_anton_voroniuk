import asyncio
from claude_agent_sdk import (query, ClaudeAgentOptions)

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
        print(type(message).__name__)
        

asyncio.run(main())