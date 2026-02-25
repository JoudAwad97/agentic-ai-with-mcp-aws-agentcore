"""
Chain builders for the Place Finder workflow.

Creates LangChain chains (prompt | model) for each workflow node:
1. Search Agent chain (with tools)
2. Router chain (intent classification)
3. Simple Response chain
4. Reflection chain (quality evaluation)

All chain builders are async to support loading prompts from MCP server.
"""

from typing import NamedTuple

from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables import Runnable
from loguru import logger

from src.application.orchestrator.workflow.tools import get_orchestrator_tools
from src.infrastructure.model import get_model, ModelType
from src.infrastructure.prompt_loader import get_prompt


class PromptMetadata(NamedTuple):
    """Metadata about the prompt used for observability tracing."""
    name: str
    version: str | None
    id: str | None
    arn: str | None


class SearchAgentChainResult(NamedTuple):
    """Result containing the search agent chain and its prompt metadata."""
    chain: Runnable
    prompt_metadata: PromptMetadata


def _escape_braces(text: str) -> str:
    """
    Escape curly braces to prevent ChatPromptTemplate from interpreting
    them as variables.
    """
    return text.replace("{", "{{").replace("}", "}}")


async def get_search_agent_chain(
    customer_name: str = "Guest",
    actor_id: str = "user:default",
    latitude: float | None = None,
    longitude: float | None = None,
) -> SearchAgentChainResult:
    """
    Create the search agent chain with bound tools for place finding.

    Loads the agent scope prompt from MCP server (with local fallback).
    Injects runtime context (actor_id, location) into the system prompt so
    the LLM can pass them to MCP tools that require them.
    """
    logger.info("Creating search agent chain")

    model = get_model(temperature=0.5, model_type=ModelType.ORCHESTRATOR)

    tools = await get_orchestrator_tools()
    tool_names = [t.name for t in tools]

    # Bind the tools to the model
    model = model.bind_tools(tools)

    # Load prompt from MCP (falls back to local)
    prompt_text = await get_prompt("holiday_planner_agent_scope")

    # Substitute {{user_name}} with the customer name
    safe_name = _escape_braces(customer_name)
    system_message = prompt_text.replace("{{user_name}}", safe_name)

    # Inject runtime context the LLM needs to pass to MCP tools
    system_message += (
        f"\n\n<user_context>"
        f"\nThe current user's actor_id is: {actor_id}"
        f"\nWhen calling any preference or memory tools, use this exact actor_id value."
        f"\n</user_context>"
    )

    # Inject user location context if coordinates are available
    if latitude is not None and longitude is not None:
        system_message += (
            "\n\n<user_location>"
            f"\nThe user's current location coordinates are:"
            f"\n- Latitude: {latitude}"
            f"\n- Longitude: {longitude}"
            "\nUse these coordinates when the user asks about nearby places, "
            "weather at their location, or directions from their current location. "
            "You do not need to ask the user for their location — you already have it."
            "\n</user_location>"
        )

    # Escape remaining braces for ChatPromptTemplate
    system_message = _escape_braces(system_message)

    prompt_metadata = PromptMetadata(
        name="holiday_planner_agent_scope",
        version=None,
        id=None,
        arn=None,
    )

    logger.debug(
        f"Search agent prompt: name={prompt_metadata.name}, tools={tool_names}"
    )

    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", system_message),
            MessagesPlaceholder(variable_name="messages"),
        ]
    )

    return SearchAgentChainResult(
        chain=prompt | model,
        prompt_metadata=prompt_metadata,
    )


async def get_router_chain() -> Runnable:
    """
    Create the router chain for intent classification.

    Classifies user intent into:
    - place_search: User wants to find places, plan trips, etc.
    - simple: Greetings, thanks, questions about the assistant
    - off_topic: Unrelated questions

    Uses a fast model for low latency routing decisions.
    """
    logger.debug("Creating router chain for intent classification")

    model = get_model(temperature=0.0, model_type=ModelType.ROUTER)

    prompt_text = await get_prompt("router_intent_classifier")
    system_message = _escape_braces(prompt_text)

    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", system_message),
            MessagesPlaceholder(variable_name="messages"),
        ]
    )

    return prompt | model


async def get_simple_response_chain(customer_name: str = "Guest") -> Runnable:
    """
    Create the simple response chain for non-place queries.

    Handles greetings, thanks, capabilities questions, off-topic redirections.
    """
    logger.debug(f"Creating simple response chain for {customer_name}")

    model = get_model(temperature=0.7, model_type=ModelType.ORCHESTRATOR)

    prompt_text = await get_prompt("simple_response")

    # Substitute {{user_name}} with the customer name
    safe_name = _escape_braces(customer_name)
    system_message = prompt_text.replace("{{user_name}}", safe_name)
    system_message = _escape_braces(system_message)

    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", system_message),
            MessagesPlaceholder(variable_name="messages"),
        ]
    )

    return prompt | model


async def get_reflection_chain() -> Runnable:
    """
    Create the reflection chain for quality evaluation.

    Reviews gathered information and decides if more tool calls are needed.
    Uses temperature 0.0 for deterministic evaluation.
    """
    logger.debug("Creating reflection chain for quality evaluation")

    model = get_model(temperature=0.0, model_type=ModelType.REFLECTION)

    prompt_text = await get_prompt("reflection_quality_review")
    system_message = _escape_braces(prompt_text)

    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", system_message),
            MessagesPlaceholder(variable_name="messages"),
        ]
    )

    return prompt | model
