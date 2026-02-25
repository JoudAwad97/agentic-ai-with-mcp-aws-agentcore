"""
Conditional edge functions for the Place Finder workflow graph.

Implements three routing decisions:
1. route_by_intent: Router → Search Agent or Simple Response
2. should_continue_search_agent: Search Agent → Tools or Reflection
3. should_continue_after_reflection: Reflection → Search More or Done
"""

from typing import Literal

from langchain_core.messages import AIMessage
from loguru import logger

from src.application.orchestrator.workflow.state import OrchestratorState


# Maximum tool calls per turn to prevent excessive latency
# Holiday planning chains multiple tools: search → details → weather → directions
# A typical turn needs ~10-12 calls, so 20 gives headroom without runaway loops
MAX_TOOL_CALLS_PER_TURN = 20

# Maximum reflection iterations to prevent infinite loops
MAX_REFLECTIONS = 2


def route_by_intent(
    state: OrchestratorState,
) -> Literal["place_search_agent", "simple_response"]:
    """
    Route based on the classified intent from the router node.

    - place_search → place_search_agent_node (full ReAct + Reflection with tools)
    - simple → simple_response_node (direct response, no tools)
    - off_topic → simple_response_node (redirect response, no tools)
    """
    intent = state.get("intent", "place_search")

    if intent == "place_search":
        logger.debug("Routing to place_search_agent (place_search intent)")
        return "place_search_agent"
    else:
        logger.debug(f"Routing to simple_response ({intent} intent)")
        return "simple_response"


def should_continue_search_agent(
    state: OrchestratorState,
) -> Literal["tools", "reflect"]:
    """
    Determine if the search agent should continue to tools or go to reflection.

    ReAct + Reflection pattern:
    - If the agent has tool calls → route to tools → back to search_agent
    - If no tool calls → route to reflection (NOT directly to end)

    The reflection node decides whether to continue or finish.
    """
    messages = state.get("messages", [])
    tool_call_count = state.get("tool_call_count", 0)

    if not messages:
        logger.debug("No messages in state, routing to reflection")
        return "reflect"

    last_message = messages[-1]

    # Check if the last message is an AIMessage with tool calls
    if isinstance(last_message, AIMessage) and last_message.tool_calls:
        # Check if we've hit the tool call limit
        if tool_call_count >= MAX_TOOL_CALLS_PER_TURN:
            logger.warning(
                f"Tool call limit ({MAX_TOOL_CALLS_PER_TURN}) reached, "
                "routing to reflection"
            )
            return "reflect"

        logger.debug(
            f"Search agent: tool calls detected (count: {tool_call_count + 1}), "
            "routing to tools"
        )
        return "tools"

    # No tool calls — agent has finished its ReAct loop, go to reflection
    logger.debug("Search agent: no tool calls, routing to reflection")
    return "reflect"


def should_continue_after_reflection(
    state: OrchestratorState,
) -> Literal["search_more", "done"]:
    """
    After reflection: decide whether more data is needed or response is complete.

    - If reflection says NEEDS_MORE_DATA and we haven't hit max reflections → search_more
    - Otherwise → done (proceed to memory hook and END)
    """
    needs_more = state.get("needs_more_data", False)
    reflection_count = state.get("reflection_count", 0)

    if needs_more and reflection_count < MAX_REFLECTIONS:
        logger.info(
            f"Reflection {reflection_count}: needs more data, "
            "routing back to search agent"
        )
        return "search_more"

    if needs_more and reflection_count >= MAX_REFLECTIONS:
        logger.info(
            f"Reflection limit ({MAX_REFLECTIONS}) reached, proceeding to response"
        )

    logger.debug(f"Reflection {reflection_count}: complete, proceeding to memory hook")
    return "done"
