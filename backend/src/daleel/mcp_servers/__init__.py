"""The 5 MCP servers — the ONLY surface the LLM can act through.

Each server is a thin FastMCP adapter over one service: validate input → call the service → return a
structured result + an instruction telling the agent what it may say. No business rules live here.
"""
