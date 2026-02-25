# PlaceFinder — AI-Powered Travel Assistant

An AI travel planning assistant built with **AWS Bedrock AgentCore**, the **Model Context Protocol (MCP)**, **LangGraph**, and **Chainlit**. Ask it about places, get directions, check the weather, and plan trips — all through a conversational interface.

## Architecture

```
                         Browser
                           |
                           v
                  +------------------+
                  |   Chainlit UI    |  (App Runner)
                  +--------+---------+
                           |
                           v
                  +------------------+
                  | LangGraph Agent  |  (AgentCore Runtime — HTTP)
                  | Router + ReAct   |
                  | + Reflection     |
                  +--------+---------+
                           |
              +------------+------------+
              |                         |
              v                         v
     +------------------+     +------------------+
     |   MCP Gateway    |     | AgentCore Memory |
     | (public, no auth)|     | (preferences)    |
     +--------+---------+     +------------------+
              |
              v
     +------------------+
     |   MCP Server     |  (AgentCore Runtime — MCP)
     |   FastMCP        |
     |   9 tools        |
     +------------------+
              |
    +---------+---------+----------+
    |         |         |          |
    v         v         v          v
 Google    Google   OpenRoute   AgentCore
 Places    Weather  Service     Memory
```

### Components

| Component | Directory | Description |
|-----------|-----------|-------------|
| **MCP Server** | `place-finder-mcp/` | FastMCP server exposing 9 tools across 4 namespaces (places, weather, routing, preferences) |
| **Agent** | `place-finder-agent/` | LangGraph workflow with Router, ReAct agent, Reflection, and Guardrails |
| **UI** | `place-finder-ui/` | Chainlit web chat interface with location awareness |
| **Infrastructure** | `place-finder-infra/` | AWS CDK (TypeScript) — 5 stacks for the full deployment |

### MCP Tools

| Namespace | Tool | Description |
|-----------|------|-------------|
| `places` | `search_places` | Search places by keyword |
| `places` | `search_nearby_places` | Find nearby places by coordinates |
| `places` | `get_place_details` | Get full details for a Google Place ID |
| `routing` | `geocode` | Convert address to coordinates |
| `routing` | `get_directions` | Turn-by-turn directions between two points |
| `weather` | `get_current_weather` | Current weather at coordinates |
| `weather` | `get_weather_forecast` | Multi-day weather forecast |
| `preferences` | `store_user_preference` | Save a user preference to memory |
| `preferences` | `get_user_preferences` | Search stored preferences |

---

## Prerequisites

- **Python 3.11+**
- **Docker** (for running services locally or building images)
- **Node.js 20+** and **npm** (for CDK infrastructure)
- **AWS CLI v2** (for cloud deployment)
- **uv** (Python package manager — used in all Dockerfiles)

### API Keys

| Key | Where to get it |
|-----|-----------------|
| Google Places API Key | [Google Cloud Console](https://console.cloud.google.com/apis/credentials) — enable Places API and Weather API |
| OpenRouteService API Key | [openrouteservice.org](https://openrouteservice.org/dev/#/signup) (free tier available) |

---

## Local Development

### 1. Clone and configure

```bash
git clone <repo-url>
cd holiday-mcp-agentic-ai-system-agentcore
```

### 2. Run the MCP Server

```bash
cd place-finder-mcp

# Create your .env from the example
cp .env.example .env
# Fill in: GOOGLE_PLACES_API_KEY, OPEN_ROUTE_SERVICE_API_KEY

# Option A: Docker (recommended)
docker build -t placefinder-mcp .
docker run -p 8000:8000 --env-file .env placefinder-mcp

# Option B: Local Python
uv sync
uv run python -m src.main
```

The MCP server will be available at `http://localhost:8000/mcp`.

You can test it with the MCP Inspector:

```bash
npx @modelcontextprotocol/inspector
# Transport: Streamable HTTP → URL: http://localhost:8000/mcp → Connect
```

### 3. Run the Agent

```bash
cd place-finder-agent

# Create your .env from the example
cp .env.example .env
# For local dev, set:
#   GATEWAY_URL=http://localhost:8000/mcp  (points to local MCP)
#   Set model IDs, disable guardrails if no AWS access

# Option A: Docker
docker build -t placefinder-agent .
docker run -p 8080:8080 --env-file .env placefinder-agent

# Option B: Local Python
uv sync
uv run python -m src.main
```

The agent API will be available at `http://localhost:8080/invocations`.

### 4. Run the UI

```bash
cd place-finder-ui

# Create your .env from the example
cp .env.example .env
# Set: AGENT_CONNECTION_MODE=local
# Set: AGENTCORE_API_URL=http://localhost:8080/invocations

# Option A: Docker
docker build -t placefinder-ui .
docker run -p 8000:8000 --env-file .env placefinder-ui

# Option B: Local Python
uv sync
uv run chainlit run app.py --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000` in your browser to chat with the assistant.

---

## Cloud Deployment (AWS)

The project deploys to AWS using CDK with a GitHub Actions workflow.

### AWS Resources Created

| Stack | Resources |
|-------|-----------|
| **EcrStack** | 3 ECR repositories (mcp, agent, ui) |
| **AgentCoreStack** | MCP Runtime, AgentCore Memory, 4 Bedrock Prompts, Cognito (User Pool, App Client, OAuth2), Secrets Manager, OpenTelemetry config |
| **GatewayStack** | MCP Gateway (public endpoint), Gateway Target, OAuth2 credential provider Lambda |
| **AgentStack** | Agent Runtime (HTTP), Bedrock Guardrail (content filtering, topic blocking, PII protection) |
| **UiStack** | App Runner service (Chainlit UI) |

### Setup GitHub Secrets

Add these secrets in your GitHub repository settings (`Settings > Secrets and variables > Actions`):

| Secret | Description |
|--------|-------------|
| `AWS_ACCESS_KEY_ID` | IAM access key with permissions for CDK deployment |
| `AWS_SECRET_ACCESS_KEY` | Corresponding secret key |

### Deploy

**Automatic:** Push to `main` — the workflow detects changed paths and deploys only affected components.

**Manual:** Go to `Actions > Deploy PlaceFinder > Run workflow` and select:
- **Components**: `all`, `infra-only`, `mcp`, `agent`, or `ui`
- **Image tag**: Custom tag or leave blank for commit SHA
- **API keys**: Optionally set Google and OpenRouteService keys (stored in Secrets Manager)

### First-time deployment

```bash
# 1. Bootstrap CDK (one-time per account/region)
cd place-finder-infra
npm ci
npx cdk bootstrap aws://<ACCOUNT_ID>/us-east-2

# 2. Deploy all stacks
npx cdk deploy --all \
  -c imageUri=<ACCOUNT_ID>.dkr.ecr.us-east-2.amazonaws.com/placefinder-mcp:latest \
  -c agentImageUri=<ACCOUNT_ID>.dkr.ecr.us-east-2.amazonaws.com/placefinder-agent:latest \
  -c uiImageUri=<ACCOUNT_ID>.dkr.ecr.us-east-2.amazonaws.com/placefinder-ui:latest

# 3. Set API keys in Secrets Manager
aws secretsmanager put-secret-value \
  --secret-id "placeFinder/google-api-key" \
  --secret-string '{"api_key":"YOUR_GOOGLE_API_KEY"}'

aws secretsmanager put-secret-value \
  --secret-id "placeFinder/openrouteservice-api-key" \
  --secret-string '{"api_key":"YOUR_ORS_API_KEY"}'
```

### Destroy

**Via GitHub Actions:** Go to `Actions > Destroy PlaceFinder Infrastructure > Run workflow`:
- Select the scope (`all` or individual stacks)
- Type `destroy` in the confirmation field
- Optionally enable ECR image deletion

**Via CLI:**

```bash
cd place-finder-infra
npx cdk destroy --all
```

---

## Project Structure

```
.
├── .github/workflows/
│   ├── deploy.yml           # Build and deploy workflow
│   └── destroy.yml          # Infrastructure teardown workflow
├── place-finder-mcp/        # MCP Server (FastMCP)
│   ├── src/
│   │   ├── main.py          # Uvicorn entry point (port 8000)
│   │   ├── config.py        # Environment settings
│   │   ├── clients/         # API clients (Google, ORS, Memory)
│   │   ├── servers/         # MCP server definitions + tool registry
│   │   ├── schemas/         # Pydantic models
│   │   ├── prompts/         # Bedrock prompt definitions
│   │   ├── infrastructure/  # Observability, prompt manager
│   │   └── utils/           # Formatters and helpers
│   ├── Dockerfile
│   └── pyproject.toml
├── place-finder-agent/       # LangGraph Agent
│   ├── src/
│   │   ├── main.py          # ASGI entry point
│   │   ├── config.py        # Environment settings
│   │   ├── application/     # Orchestrator workflow (graph, nodes, edges)
│   │   ├── domain/          # Domain models
│   │   ├── infrastructure/  # API server, integrations
│   │   └── utils/           # Helpers
│   ├── Dockerfile
│   └── pyproject.toml
├── place-finder-ui/          # Chainlit Web UI
│   ├── app.py               # Chainlit session handler
│   ├── Dockerfile
│   └── pyproject.toml
├── place-finder-infra/       # AWS CDK Infrastructure
│   ├── bin/cdk.ts           # CDK app entry point
│   ├── lib/stacks/          # 5 CDK stacks
│   ├── lib/lambda/          # OAuth2 custom resource
│   └── package.json
├── ARCHITECTURE.md           # Architecture and connection guide
└── README.md                 # This file
```

---

## Environment Variables

Each service has a `.env.example` file. Key variables:

### MCP Server (`place-finder-mcp/.env.example`)
| Variable | Description |
|----------|-------------|
| `GOOGLE_PLACES_API_KEY` | Google Places + Weather API key |
| `OPEN_ROUTE_SERVICE_API_KEY` | OpenRouteService API key |
| `AGENTCORE_MEMORY_ID` | Memory ID from CDK output (cloud only) |
| `BEDROCK_PROMPT_ID` | Prompt ID from CDK output (cloud only) |

### Agent (`place-finder-agent/.env.example`)
| Variable | Description |
|----------|-------------|
| `GATEWAY_URL` | MCP Gateway URL (or local MCP URL) |
| `GATEWAY_ID` | Gateway ID from CDK output |
| `RUNTIME_URL` / `RUNTIME_ID` | Direct Runtime access for prompts |
| `COGNITO_CLIENT_ID` / `SECRET` / `TOKEN_ENDPOINT` | Auth for direct Runtime |
| `BEDROCK_GUARDRAIL_ID` | Guardrail ID from CDK output |
| `ORCHESTRATOR_MODEL_ID` | Claude model for the ReAct agent |
| `ROUTER_MODEL_ID` | Claude model for intent routing |

### UI (`place-finder-ui/.env.example`)
| Variable | Description |
|----------|-------------|
| `AGENT_CONNECTION_MODE` | `local` or `aws` |
| `AGENTCORE_API_URL` | Agent URL for local mode |
| `AGENT_RUNTIME_ARN` | Agent Runtime ARN for AWS mode |

---

## Agent Workflow

```
User message
     |
     v
  [Router] — classifies intent → place_search | simple | off_topic
     |
     +---> [Simple Response] — greetings, thanks, off-topic (no tools)
     |
     +---> [Place Search Agent] — ReAct loop with MCP tools
                |
                +---> [Tool Calls] — executes via MCP Gateway
                |
                +---> [Reflection] — evaluates response quality
                |         |
                |    needs more? → back to Place Search Agent
                |         |
                |    complete → [Memory Hook] → save preferences
                |
                v
           Final response
```

The agent uses **Bedrock Guardrails** for content safety (hate speech, PII, off-topic filtering) and **AgentCore Memory** to remember user preferences across sessions.

---

## Observability

All services are instrumented with **OpenTelemetry** (AWS X-Ray distro):
- **Traces**: Distributed tracing across MCP server, agent, and tools
- **Metrics**: Request counts, latencies, error rates
- **Logs**: Structured logging via CloudWatch Logs

Traces flow through: `UI → Agent Runtime → MCP Gateway → MCP Runtime → External APIs`

---

## License

This project is provided as-is for educational and demonstration purposes.
