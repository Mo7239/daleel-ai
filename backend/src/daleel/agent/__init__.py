"""The sales agent: one LangGraph ReAct agent over the 17 MCP tools, with code around it.

    mcp_tools      the tools, bound per turn to a signed token (identity never comes from the model)
    conversations  which conversation a turn runs in, and proof it belongs to the customer who sent it
    checkpoint     conversation memory in Redis 8 (shallow saver, finished writes dropped)
    state          what the graph remembers (state) and what one turn carries (context)
    window         what the model sees of the conversation; what gets compacted
    context        the fresh facts block rebuilt from MySQL every turn
    write_gate     bookings / reschedules / cancellations need a confirmation in a later message
    prompt         the fixed system prompt (prompts/system.md) + how a model call is assembled
    graph          load_context → agent ⇄ tools → finalize
    memory         summarising old turns without numbers
    runner         one message → one reply: lock, time box, repair, transcript, compaction
    wiring         builds everything from settings
"""
