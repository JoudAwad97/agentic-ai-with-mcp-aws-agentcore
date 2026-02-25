import json
import os
import uuid

import aiohttp
import chainlit as cl
from chainlit.input_widget import TextInput


# --- Connection mode configuration ---
# Set AGENT_CONNECTION_MODE to "aws" to invoke the deployed AgentCore Runtime on AWS.
# Set to "local" (or leave unset) to call the local API server.
AGENT_CONNECTION_MODE = os.environ.get("AGENT_CONNECTION_MODE", "local").lower()

# Local mode settings
AGENTCORE_API_URL = os.environ.get("AGENTCORE_API_URL", "http://localhost:8080/invocations")

# AWS mode settings
AGENT_RUNTIME_ARN = os.environ.get("AGENT_RUNTIME_ARN", "")
AWS_REGION = os.environ.get("AWS_REGION", "us-east-2")

# Lazily initialized boto3 client for AWS mode
_agentcore_client = None


def _get_agentcore_client():
    """Get or create the boto3 bedrock-agentcore client (lazy init)."""
    global _agentcore_client
    if _agentcore_client is None:
        import boto3
        _agentcore_client = boto3.client("bedrock-agentcore", region_name=AWS_REGION)
    return _agentcore_client


async def _detect_location_by_ip() -> tuple[float, float, str] | None:
    """Detect approximate location via IP geolocation. Returns (lat, lng, city) or None."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
            async with session.get("http://ip-api.com/json/?fields=status,lat,lon,city,regionName,country") as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
                if data.get("status") != "success":
                    return None
                lat = data.get("lat")
                lon = data.get("lon")
                city = data.get("city", "")
                region = data.get("regionName", "")
                country = data.get("country", "")
                location_name = ", ".join(filter(None, [city, region, country]))
                return (float(lat), float(lon), location_name)
    except Exception:
        return None


@cl.on_settings_update
async def settings_update(settings):
    """Handle settings updates (customer name)."""
    cl.user_session.set("customer_name", settings.get("customer_name", "Guest"))
    await cl.Message(
        content=f"Settings updated! Welcome, **{settings.get('customer_name', 'Guest')}**!"
    ).send()


@cl.on_chat_start
async def on_chat_start():
    """Initialize the chat session: settings, conversation ID, and location detection."""
    # Set up settings panel
    settings = await cl.ChatSettings(
        [
            TextInput(
                id="customer_name",
                label="Your Name",
                placeholder="Enter your name",
                initial="Guest",
            ),
        ]
    ).send()

    customer_name = settings.get("customer_name", "Guest")
    cl.user_session.set("customer_name", customer_name)
    cl.user_session.set("conversation_id", str(uuid.uuid4()))
    cl.user_session.set("location_granted", False)
    cl.user_session.set("latitude", None)
    cl.user_session.set("longitude", None)

    # Detect location via IP geolocation
    detecting_msg = cl.Message(content="Detecting your location...")
    await detecting_msg.send()

    location = await _detect_location_by_ip()

    if location:
        lat, lng, location_name = location
        cl.user_session.set("location_granted", True)
        cl.user_session.set("latitude", lat)
        cl.user_session.set("longitude", lng)

        detecting_msg.content = (
            f"Location detected: **{location_name}** ({lat:.4f}, {lng:.4f})\n\n"
            f"Welcome, **{customer_name}**! I'm your holiday planning assistant. "
            "I can help you find places, check weather, get directions, and plan trips.\n\n"
            "What would you like to explore today?\n\n"
            "*Tip: To use a different location, type `!location <lat> <lng>` (e.g., `!location 40.7128 -74.0060`). "
            "Click the settings icon to update your name.*"
        )
        await detecting_msg.update()
    else:
        detecting_msg.content = (
            "Could not detect your location automatically.\n\n"
            "Please provide your coordinates by typing:\n"
            "`!location <latitude> <longitude>`\n\n"
            "Example: `!location 40.7128 -74.0060` (New York City)"
        )
        await detecting_msg.update()


@cl.on_message
async def on_message(message: cl.Message):
    """Handle incoming messages — support !location command, gate on location, then invoke agent."""

    # Handle !location command to set/override coordinates
    text = message.content.strip()
    if text.lower().startswith("!location"):
        parts = text.split()
        if len(parts) >= 3:
            try:
                lat = float(parts[1])
                lng = float(parts[2])
                if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                    raise ValueError("out of range")
                cl.user_session.set("location_granted", True)
                cl.user_session.set("latitude", lat)
                cl.user_session.set("longitude", lng)
                await cl.Message(
                    content=f"Location updated to **({lat:.4f}, {lng:.4f})**. You're all set — ask me anything!"
                ).send()
                return
            except (ValueError, IndexError):
                pass
        await cl.Message(
            content="Invalid format. Use: `!location <latitude> <longitude>`\n\nExample: `!location 40.7128 -74.0060`"
        ).send()
        return

    # Gate: location must be set
    if not cl.user_session.get("location_granted"):
        await cl.Message(
            content=(
                "Please set your location first by typing:\n"
                "`!location <latitude> <longitude>`\n\n"
                "Example: `!location 40.7128 -74.0060`"
            ),
        ).send()
        return

    customer_name = cl.user_session.get("customer_name", "Guest")
    conversation_id = cl.user_session.get("conversation_id")
    latitude = cl.user_session.get("latitude")
    longitude = cl.user_session.get("longitude")

    msg = cl.Message(content="")
    await msg.send()

    await _invoke_agent(msg, message.content, customer_name, conversation_id, latitude, longitude)


# ---------------------------------------------------------------------------
# SSE line generators (local vs AWS)
# ---------------------------------------------------------------------------

async def _local_sse_lines(payload):
    """Yield SSE lines from the local HTTP API."""
    timeout = aiohttp.ClientTimeout(total=120)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            AGENTCORE_API_URL,
            json=payload,
            headers={"Content-Type": "application/json"},
        ) as response:
            response.raise_for_status()
            line_buffer = ""
            async for chunk_bytes in response.content.iter_any():
                line_buffer += chunk_bytes.decode("utf-8", errors="replace")
                while "\n" in line_buffer:
                    line, line_buffer = line_buffer.split("\n", 1)
                    yield line.strip()


async def _aws_sse_lines(payload, conversation_id):
    """Yield SSE lines from the AWS Bedrock AgentCore Runtime."""
    import asyncio

    client = _get_agentcore_client()
    loop = asyncio.get_running_loop()
    response = await loop.run_in_executor(
        None,
        lambda: client.invoke_agent_runtime(
            agentRuntimeArn=AGENT_RUNTIME_ARN,
            qualifier="DEFAULT",
            runtimeSessionId=conversation_id,
            payload=json.dumps(payload),
        ),
    )

    content_type = response.get("contentType", "")
    if "text/event-stream" in content_type:
        for line in response["response"].iter_lines(chunk_size=1):
            if line:
                yield line.decode("utf-8")
    else:
        for event in response.get("response", []):
            chunk = event.decode("utf-8") if isinstance(event, bytes) else str(event)
            yield f'data: {json.dumps({"chunk": chunk})}'


# ---------------------------------------------------------------------------
# Agent invocation
# ---------------------------------------------------------------------------

async def _invoke_agent(
    msg: cl.Message,
    user_input: str,
    customer_name: str,
    conversation_id: str,
    latitude: float | None = None,
    longitude: float | None = None,
):
    """Invoke the agent via local API or AWS AgentCore Runtime and stream the response."""
    if AGENT_CONNECTION_MODE == "aws" and not AGENT_RUNTIME_ARN:
        msg.content = "Configuration Error: `AGENT_RUNTIME_ARN` is required when `AGENT_CONNECTION_MODE=aws`."
        await msg.update()
        return

    payload = {
        "prompt": user_input,
        "customer_name": customer_name,
        "conversation_id": conversation_id,
    }

    # Include coordinates if available
    if latitude is not None and longitude is not None:
        payload["latitude"] = latitude
        payload["longitude"] = longitude

    full_response = ""

    try:
        if AGENT_CONNECTION_MODE == "aws":
            lines = _aws_sse_lines(payload, conversation_id)
        else:
            lines = _local_sse_lines(payload)

        async for line in lines:
            if not line or not line.startswith("data: "):
                continue

            json_str = line[6:]
            try:
                data = json.loads(json_str)

                # Handle nested SSE format
                if isinstance(data, str) and data.startswith("data: "):
                    data = json.loads(data[6:].strip())

                if isinstance(data, dict):
                    if "chunk" in data:
                        chunk = data["chunk"]
                        await msg.stream_token(chunk)
                        full_response += chunk

                    elif "blocked" in data and data.get("blocked"):
                        blocked_msg = data.get("message", "Your message was blocked by the safety filter.")
                        msg.content = blocked_msg
                        await msg.update()
                        return

                    elif "error" in data:
                        msg.content = f"Error: {data['error']}"
                        await msg.update()
                        return

            except json.JSONDecodeError:
                continue

        msg.content = full_response if full_response else "No response received."
        await msg.update()

    except aiohttp.ClientResponseError as e:
        msg.content = f"API Error (status {e.status}). Please try again."
        await msg.update()
    except aiohttp.ClientError:
        msg.content = (
            "Connection Error: Could not connect to the agent API. "
            "Please ensure the API server is running at "
            f"`{AGENTCORE_API_URL}`."
        )
        await msg.update()
    except Exception as e:
        if AGENT_CONNECTION_MODE == "aws":
            error_name = type(e).__name__
            msg.content = f"AWS Runtime Error ({error_name}). Please try again or contact support."
        else:
            msg.content = "An unexpected error occurred. Please try again."
        await msg.update()


if __name__ == "__main__":
    from chainlit.cli import run_chainlit
    run_chainlit(__file__)
