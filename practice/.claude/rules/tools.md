---
paths:
  - Section_5_Tools_and_MCP_Integration_D8/"mcp_server.py"
  - */"tool_*.py"
  - */"*agent*.py"
---

# Tool code
- Every tool function logs its call before doing anytjing else.
- Keep customerMessage free of internal details; put those in developerMessage.