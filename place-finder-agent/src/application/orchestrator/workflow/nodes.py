"""
Workflow nodes for the Place Finder orchestrator.

5 nodes implementing the Router + ReAct + Reflection pattern:
1. router_node - Intent classification
2. place_search_agent_node - ReAct loop for place search
3. simple_response_node - Direct response without tools
4. reflection_node - Quality evaluation after ReAct
5. memory_post_hook - Save conversation turn to memory
"""

import asyncio

from langchain_core.messages import HumanMessage, AIMessage
from langchain_core.runnables import RunnableConfig
from loguru import logger

from src.application.orchestrator.workflow.state import OrchestratorState, IntentType
from src.application.orchestrator.workflow.chains import (
    get_search_agent_chain,
    get_router_chain,
    get_simple_response_chain,
    get_reflection_chain,
)
from src.infrastructure.model import extract_text_content as _extract_text_content
from src.infrastructure.observability import get_observability_manager
from src.utils.trace_context import from_config, span_attrs
from src.application.orchestrator.workflow.tools import call_mcp_tool, SAVE_CONVERSATION_TURN_TOOL


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------


async def place_search_agent_node(
    state: OrchestratorState,
    config: RunnableConfig,
) -> dict:
    """
    Search agent node implementing the ReAct (Reasoning + Acting) pattern.

    This node handles place search requests using the search agent chain
    which has tools bound for finding places, weather, directions, etc.
    """
    observability = get_observability_manager()
    ctx = from_config(config)

    tool_call_count = state.get("tool_call_count", 0)
    react_iteration = tool_call_count + 1
    messages = list(state["messages"])

    chain_result = await get_search_agent_chain(
        customer_name=ctx.customer_name,
        actor_id=ctx.actor_id,
        latitude=state.get("latitude"),
        longitude=state.get("longitude"),
    )
    pm = chain_result.prompt_metadata

    logger.debug(
        f"Search agent invoked: iteration={react_iteration}, "
        f"messages={len(messages)}, prompt_version={pm.version}"
    )

    with observability.traced_node(
        "search_agent.invoke",
        step_name="search_agent",
        attributes=span_attrs(
            ctx,
            **{
                "prompt.name": pm.name,
                "prompt.version": pm.version or "unknown",
                "react.iteration": react_iteration,
                "message.count": len(messages),
            },
        ),
    ) as trace_ctx:
        response = await chain_result.chain.ainvoke({"messages": messages}, config)

        has_tool_calls = hasattr(response, "tool_calls") and response.tool_calls
        tool_names = [tc.get("name", "unknown") for tc in response.tool_calls] if has_tool_calls else []

        trace_ctx["react.has_tool_calls"] = str(has_tool_calls)
        trace_ctx["react.tool_names"] = ",".join(tool_names) if tool_names else "none"

    new_tool_count = tool_call_count + (len(response.tool_calls) if has_tool_calls else 0)

    if has_tool_calls:
        logger.debug(f"Search agent requested tools: {tool_names}")
    else:
        logger.debug("Search agent provided Final Answer (no tool calls)")

    return {
        "messages": response,
        "tool_call_count": new_tool_count,
        "made_tool_calls": state.get("made_tool_calls", False) or has_tool_calls,
    }


async def router_node(
    state: OrchestratorState,
    config: RunnableConfig,
) -> dict:
    """
    Router node that classifies user intent for routing decisions.

    Intent types:
    - place_search: Route to the search agent with tools
    - simple: Route to simple response (no tools needed)
    - off_topic: Route to simple response with redirect
    """
    observability = get_observability_manager()
    messages = list(state["messages"])
    router_chain = await get_router_chain()

    with observability.traced_node(
        "router.classify",
        step_name="router",
        attributes={"message.count": len(messages)},
    ) as trace_ctx:
        response = await router_chain.ainvoke({"messages": messages}, config)
        response_text = _extract_text_content(response.content).strip().lower()

        if "place_search" in response_text:
            intent: IntentType = "place_search"
        elif "simple" in response_text:
            intent = "simple"
        elif "off_topic" in response_text:
            intent = "off_topic"
        else:
            logger.warning(f"Unclear intent: {response_text}, defaulting to place_search")
            intent = "place_search"

        trace_ctx["intent"] = intent

    logger.info(f"Router classified intent: {intent}")
    return {"intent": intent}


async def simple_response_node(
    state: OrchestratorState,
    config: RunnableConfig,
) -> dict:
    """
    Simple response node for handling non-place queries.

    Generates responses for greetings, thanks, capabilities questions,
    and off-topic redirections. No tools are invoked.
    """
    observability = get_observability_manager()
    ctx = from_config(config)
    intent = state.get("intent", "simple")
    messages = list(state["messages"])

    simple_chain = await get_simple_response_chain(customer_name=ctx.customer_name)

    with observability.traced_node(
        "simple_response.generate",
        step_name="simple_response",
        attributes=span_attrs(ctx, intent=intent),
    ):
        response = await simple_chain.ainvoke({"messages": messages}, config)

    logger.debug(f"Simple response generated for intent: {intent}")
    return {"messages": response}


async def reflection_node(
    state: OrchestratorState,
    config: RunnableConfig,
) -> dict:
    """
    Reflection node: Reviews gathered information for completeness.

    After the ReAct loop completes (agent has no more tool calls), this node
    reviews all tool results and decides if more calls are needed.
    Maximum 2 reflection iterations to prevent infinite loops.
    """
    observability = get_observability_manager()
    reflection_count = state.get("reflection_count", 0)
    MAX_REFLECTIONS = 2

    if reflection_count >= MAX_REFLECTIONS:
        logger.info(f"Reflection limit ({MAX_REFLECTIONS}) reached, passing through")
        return {"needs_more_data": False, "reflection_count": reflection_count}

    messages = list(state["messages"])
    reflection_chain = await get_reflection_chain()

    with observability.traced_node(
        "reflection.evaluate",
        step_name="reflection",
        attributes={
            "reflection.iteration": reflection_count + 1,
            "message.count": len(messages),
        },
    ) as trace_ctx:
        response = await reflection_chain.ainvoke({"messages": messages}, config)
        response_text = _extract_text_content(response.content).strip()
        needs_more = "NEEDS_MORE_DATA" in response_text.upper()

        trace_ctx["reflection.needs_more"] = str(needs_more)
        trace_ctx["reflection.decision"] = response_text[:100]

    level = "needs more data" if needs_more else "response is complete"
    logger.info(f"Reflection {reflection_count + 1}: {level}")

    return {"needs_more_data": needs_more, "reflection_count": reflection_count + 1}


async def memory_post_hook(
    state: OrchestratorState,
    config: RunnableConfig,
) -> dict:
    """
    Post-hook node: Fire-and-forget memory save.

    Extracts the latest user input and agent response, then spawns a
    background task to persist them via MCP. Returns immediately so the
    graph reaches END without blocking on the write.
    """
    ctx = from_config(config)
    messages = state.get("messages", [])

    user_input = ""
    agent_response = ""

    for msg in reversed(messages):
        if isinstance(msg, AIMessage) and not agent_response:
            if msg.content and not msg.tool_calls:
                agent_response = _extract_text_content(msg.content)
        elif isinstance(msg, HumanMessage) and not user_input:
            user_input = _extract_text_content(msg.content)
        if user_input and agent_response:
            break

    if not user_input or not agent_response:
        logger.debug("Missing user input or agent response, skipping memory save")
        return {}

    asyncio.create_task(
        _save_memory_in_background(ctx, user_input, agent_response)
    )
    return {}


async def _save_memory_in_background(ctx, user_input: str, agent_response: str) -> None:
    """Background task that persists a conversation turn to MCP memory."""
    observability = get_observability_manager()

    try:
        with observability.traced_node(
            "memory.save_turn_via_mcp",
            step_name="memory_post_hook",
            step_type="background",
            attributes=span_attrs(ctx),
        ):
            await call_mcp_tool(SAVE_CONVERSATION_TURN_TOOL, {
                "actor_id": ctx.actor_id,
                "session_id": ctx.session_id,
                "user_input": user_input,
                "agent_response": agent_response,
            })

        logger.info(f"Memory saved in background for actor={ctx.actor_id}")

    except Exception as e:
        logger.error(f"Background memory save failed: {e}")
