"""
MCP Connection Layer for AgentCore.

Three connection modes, auto-selected based on configuration:

1. LOCAL mode (LOCAL_MCP_URL set):
   - Single connection to local MCP server for both tools and prompts
   - No auth, no tool name prefixing
   - For local development

2. DEPLOYED mode (GATEWAY_URL + RUNTIME_URL set):
   - Gateway Client: For tool proxy and invocation (no auth, prefixed tool names)
   - Prompt Client: Direct to Runtime for prompts and resources (Cognito JWT)
   - Both connections active simultaneously

3. PARTIAL mode (only GATEWAY_URL or only RUNTIME_URL):
   - Whichever is configured works; the other raises RuntimeError
"""

import time
from typing import Any

import requests
from langchain_mcp_adapters.client import MultiServerMCPClient
from loguru import logger

from src.config import settings


# Token cache for Cognito auth (used by prompt client in deployed mode)
_token_cache: dict[str, Any] = {
    "access_token": None,
    "expires_at": 0,
}


# ---------------------------------------------------------------------------
# Tool Client — Gateway or Local
# ---------------------------------------------------------------------------


def get_tool_client() -> MultiServerMCPClient:
    """
    Create MCP client for tool invocation.

    - If LOCAL_MCP_URL is set, connects to local MCP server (no auth, no prefix).
    - Otherwise, connects via AgentCore Gateway (no auth, prefixed tool names).

    Returns:
        MultiServerMCPClient configured for tool invocation.
    """
    if settings.LOCAL_MCP_URL:
        logger.debug(f"Creating tool client for LOCAL MCP: {settings.LOCAL_MCP_URL}")
        return MultiServerMCPClient(
            {
                "local_mcp": {
                    "transport": "streamable_http",
                    "url": settings.LOCAL_MCP_URL,
                }
            }
        )

    if not settings.GATEWAY_URL:
        raise RuntimeError("Missing required configuration: GATEWAY_URL (or LOCAL_MCP_URL) for tool invocation")

    logger.debug(f"Creating tool client for gateway: {settings.GATEWAY_URL}")
    return MultiServerMCPClient(
        {
            "agentcore_gateway": {
                "transport": "streamable_http",
                "url": settings.GATEWAY_URL,
            }
        }
    )


# ---------------------------------------------------------------------------
# Prompt Client — Direct to Runtime, Local, or skipped
# ---------------------------------------------------------------------------


def get_prompt_client() -> MultiServerMCPClient:
    """
    Create MCP client for prompt and resource fetching.

    - If LOCAL_MCP_URL is set, connects to local MCP server (no auth).
    - Otherwise, connects directly to AgentCore Runtime using Cognito JWT.

    Returns:
        MultiServerMCPClient configured for prompt/resource access.
    """
    if settings.LOCAL_MCP_URL:
        logger.debug(f"Creating prompt client for LOCAL MCP: {settings.LOCAL_MCP_URL}")
        return MultiServerMCPClient(
            {
                "local_mcp": {
                    "transport": "streamable_http",
                    "url": settings.LOCAL_MCP_URL,
                }
            }
        )

    if not settings.RUNTIME_URL:
        raise RuntimeError("Missing required configuration: RUNTIME_URL (or LOCAL_MCP_URL) for prompt fetching")

    logger.debug(f"Creating prompt client for runtime: {settings.RUNTIME_URL}")
    headers = _get_cognito_headers()

    return MultiServerMCPClient(
        {
            "agentcore_runtime": {
                "transport": "streamable_http",
                "url": settings.RUNTIME_URL,
                "headers": headers,
            }
        }
    )


# ---------------------------------------------------------------------------
# Cognito Authentication (deployed mode only)
# ---------------------------------------------------------------------------


def _get_cognito_headers() -> dict[str, str]:
    """
    Get Cognito JWT token for direct Runtime access.

    Caches the token and refreshes when expired (with 60s buffer).
    """
    global _token_cache

    if _token_cache["access_token"] and time.time() < _token_cache["expires_at"] - 60:
        return {"Authorization": f"Bearer {_token_cache['access_token']}"}

    if not settings.COGNITO_TOKEN_ENDPOINT:
        raise RuntimeError("Missing COGNITO_TOKEN_ENDPOINT for direct mode")
    if not settings.COGNITO_CLIENT_ID:
        raise RuntimeError("Missing COGNITO_CLIENT_ID for direct mode")
    if not settings.COGNITO_CLIENT_SECRET:
        raise RuntimeError("Missing COGNITO_CLIENT_SECRET for direct mode")

    logger.debug("Fetching new Cognito token for prompt client")

    response = requests.post(
        settings.COGNITO_TOKEN_ENDPOINT,
        data={
            "grant_type": "client_credentials",
            "client_id": settings.COGNITO_CLIENT_ID,
            "client_secret": settings.COGNITO_CLIENT_SECRET,
            "scope": f"{settings.APP_NAME}-api/mcp",
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=10,
    )
    response.raise_for_status()

    token_data = response.json()
    access_token = token_data["access_token"]
    expires_in = token_data.get("expires_in", 3600)

    _token_cache["access_token"] = access_token
    _token_cache["expires_at"] = time.time() + expires_in

    logger.debug(f"Cognito token obtained, expires in {expires_in}s")

    return {"Authorization": f"Bearer {access_token}"}


# ---------------------------------------------------------------------------
# Tool Name Resolution
# ---------------------------------------------------------------------------


def get_tool_name(base_name: str) -> str:
    """
    Resolve tool name for invocation.

    In LOCAL mode: tool names are NOT prefixed (direct MCP names).
    In DEPLOYED mode: Gateway prefixes with target name:
        "places_search_places" → "placeFinder-McpTarget___places_search_places"
    """
    if settings.LOCAL_MCP_URL:
        return base_name
    return f"placeFinder-McpTarget___{base_name}"


# ---------------------------------------------------------------------------
# Configuration Checks
# ---------------------------------------------------------------------------


def is_gateway_configured() -> bool:
    """Check if tool invocation is available (local or gateway)."""
    return bool(settings.LOCAL_MCP_URL) or bool(settings.GATEWAY_URL)
