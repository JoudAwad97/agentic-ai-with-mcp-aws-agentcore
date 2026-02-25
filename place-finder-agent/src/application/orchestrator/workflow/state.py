"""
LangGraph state definition for the Place Finder orchestrator.

Extends the standard Router + ReAct pattern with reflection fields
for quality evaluation after tool execution.
"""

from typing import Annotated, Literal, TypedDict

from langgraph.graph import add_messages
from langchain_core.messages import BaseMessage


# Intent types for routing decisions
IntentType = Literal["place_search", "simple", "off_topic"]


class OrchestratorState(TypedDict):
    """
    State for the Orchestrator Agent with Router + ReAct + Reflection pattern.

    Architecture:
        START → Router → [conditional edge based on intent]
                         ├── "simple" → Simple Response → Memory Hook → END
                         ├── "off_topic" → Simple Response → Memory Hook → END
                         └── "place_search" → Search Agent → [tools or reflect]
                                              ├── tools → Tool Node → Search Agent (loop)
                                              └── reflect → Reflection → [search_more or done]
                                                            ├── search_more → Search Agent
                                                            └── done → Memory Hook → END
    """

    # Messages with reducer that appends new messages
    messages: Annotated[list[BaseMessage], add_messages]

    # Customer name for personalization
    customer_name: str

    # Intent classification for routing (set by router_node)
    intent: IntentType

    # Tool call tracking (for efficiency limits)
    tool_call_count: int  # Number of tool calls in current turn
    made_tool_calls: bool  # Whether any tool calls were made this turn

    # Reflection tracking (for quality evaluation)
    reflection_count: int  # Number of reflection iterations completed
    needs_more_data: bool  # Set by reflection node if more tools needed

    # User location coordinates (optional, from browser geolocation)
    latitude: float | None
    longitude: float | None
