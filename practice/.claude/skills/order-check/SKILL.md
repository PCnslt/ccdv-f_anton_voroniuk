---
name: order-check
description: Check whether an order can still be returned. Use  when someone asks about returning a specific roder ID.
allowed-tools: Bash(python *)
---
Given an order ID:
1. Run `python -c "from Section_5_Tools_and_MCP_Integration_D8/mcp_server import lookup_order;print(lookup_order('<ORDER_ID>'))` from the project folder.NOTE: This may not be exact query so correct it yourself.
2. If found, say how many days ago it was delivered and whether that is inside the 30-day return window.
3. If not found, say so and ask for the correct ID. Do not guess.