from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Model configurations ---
    ORCHESTRATOR_MODEL_ID: str = Field(
        default="us.anthropic.claude-3-5-haiku-20241022-v1:0",
        description="Model for main orchestrator (tool selection, conversation management).",
    )
    ROUTER_MODEL_ID: str = Field(
        default="us.anthropic.claude-3-5-haiku-20241022-v1:0",
        description="Model for router/intent classification (lightweight, fast).",
    )
    REFLECTION_MODEL_ID: str = Field(
        default="us.anthropic.claude-3-5-haiku-20241022-v1:0",
        description="Model for reflection evaluation (quality review of gathered data).",
    )

    # --- Guardrails (from CDK — agent does NOT create these) ---
    BEDROCK_GUARDRAIL_ID: str = Field(
        default="",
        description="Bedrock guardrail ID (from CDK stack output). Agent uses, does not create.",
    )
    BEDROCK_GUARDRAIL_VERSION: str = Field(
        default="LATEST",
        description="Bedrock guardrail version. Set to 'LATEST' to auto-resolve the latest published version at startup.",
    )
    GUARDRAIL_ENABLED: bool = Field(
        default=True,
        description="Enable or disable guardrails globally.",
    )

    # --- App ---
    APP_NAME: str = Field(
        default="placeFinder",
        description="Application name — must match the Cognito resource server identifier prefix.",
    )

    # --- AWS ---
    AWS_REGION: str = Field(
        default="us-east-2",
        description="The AWS region where services are hosted.",
    )

    # --- Local MCP (for local development — overrides Gateway + Runtime) ---
    LOCAL_MCP_URL: str = Field(
        default="",
        description="Local MCP server URL (e.g., http://localhost:8000/mcp). When set, bypasses Gateway and Runtime.",
    )

    # --- AgentCore Gateway (for tool proxy and invocation) ---
    GATEWAY_URL: str = Field(
        default="",
        description="AgentCore MCP Gateway URL for tool proxy and invocation.",
    )
    GATEWAY_ID: str = Field(
        default="",
        description="AgentCore Gateway ID (used in tool name prefix).",
    )

    # --- AgentCore Runtime (for prompts and resources via direct MCP client) ---
    RUNTIME_URL: str = Field(
        default="",
        description="AgentCore Runtime URL for direct MCP access (prompts and resources).",
    )
    RUNTIME_ID: str = Field(
        default="",
        description="AgentCore Runtime ID.",
    )

    # --- Cognito (for direct Runtime auth) ---
    COGNITO_CLIENT_ID: str = Field(
        default="",
        description="Cognito App Client ID for direct Runtime auth.",
    )
    COGNITO_CLIENT_SECRET: str = Field(
        default="",
        description="Cognito App Client secret for direct Runtime auth.",
    )
    COGNITO_TOKEN_ENDPOINT: str = Field(
        default="",
        description="Cognito token endpoint URL for OAuth2 token exchange.",
    )

    # --- AgentCore Memory ---
    MEMORY_ID: str = Field(
        default="",
        description="AgentCore Memory ID. Must be set from CDK stack output.",
    )

    # --- Observability ---
    AGENT_OBSERVABILITY_ENABLED: bool = Field(
        default=True,
        description="Enable OpenTelemetry-based observability for CloudWatch GenAI Observability.",
    )
    OTEL_SERVICE_NAME: str = Field(
        default="place-finder-agent",
        description="Service name for OpenTelemetry tracing attribution.",
    )



settings = Settings()
