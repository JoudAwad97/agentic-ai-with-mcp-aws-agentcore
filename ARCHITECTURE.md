# PlaceFinder — Architecture and Connection Guide

This document covers the system architecture, how the components connect,
and all the ways to interact with the deployed services.

---

## System Architecture

```
                                Browser
                                  |
                                  v
                    +----------------------------+
                    |        Chainlit UI         |
                    |      (AWS App Runner)      |
                    |      Port 8000 / AMD64     |
                    +--------------+-------------+
                                   |
                        boto3 InvokeAgentRuntime
                                   |
                                   v
                    +----------------------------+
                    |      LangGraph Agent       |
                    |   (AgentCore Runtime HTTP)  |
                    |      Port 8080 / ARM64     |
                    |                            |
                    |   Router -> ReAct -> Reflect|
                    |   Bedrock Guardrails       |
                    +-----+----------------+-----+
                          |                |
             Tool calls   |                |  Prompt reads
             (MCP)        |                |  (MCP direct)
                          |                |
                          v                v
           +-----------------+  +-----------------------+
           |   MCP Gateway   |  |  AgentCore Runtime    |
           |  (public, NONE) |  |  (JWT Authorizer)     |
           +--------+--------+  +-----------+-----------+
                    |                       ^
      OAuth2 token  |                       |  Cognito JWT
      (auto, via    |                       |
       Token Vault) |                       |
                    v                       |
           +-------------------------------+--------+
           |            MCP Server                  |
           |      (AgentCore Runtime MCP)           |
           |      FastMCP on 0.0.0.0:8000           |
           |      Port 8000 / ARM64                 |
           +-----+-------+-------+-------+---------+
                 |       |       |       |
                 v       v       v       v
              Google  Google    ORS   AgentCore
              Places  Weather         Memory
```

### Data Flow

1. **User** opens the Chainlit UI in a browser.
2. **UI** sends the message to the **Agent Runtime** (via App Runner → AgentCore).
3. **Agent** classifies intent with the **Router** node.
4. If the intent requires tools, the **ReAct agent** calls tools through the **MCP Gateway**.
5. The **Gateway** fetches an OAuth2 token from Cognito (via Token Vault) and forwards the request to the **MCP Runtime**.
6. The **MCP Server** calls external APIs (Google Places, Weather, OpenRouteService) or AgentCore Memory.
7. Results flow back through the chain. The **Reflection** node evaluates quality and may trigger additional tool calls.
8. The final response is streamed back to the user.

---

## Component Details

### MCP Server (`place-finder-mcp/`)

| Property | Value |
|----------|-------|
| Framework | FastMCP (Python) |
| Port | 8000 |
| Protocol | MCP over Streamable HTTP |
| Architecture | ARM64 |
| Deployment | AgentCore Runtime (MCP protocol) |

**4 Mounted Servers (namespaces):**

| Namespace | Tools | External API |
|-----------|-------|-------------|
| `places` | `search_places`, `search_nearby_places`, `get_place_details` | Google Places API |
| `weather` | `get_current_weather`, `get_weather_forecast` | Google Weather API |
| `routing` | `geocode`, `get_directions` | OpenRouteService API |
| `preferences` | `store_user_preference`, `get_user_preferences` | AgentCore Memory |

Additionally exposes **prompts** (Bedrock-managed) and **resources** via MCP.

### Agent (`place-finder-agent/`)

| Property | Value |
|----------|-------|
| Framework | LangGraph + LangChain |
| Port | 8080 |
| Protocol | HTTP (ASGI) |
| Architecture | ARM64 |
| Deployment | AgentCore Runtime (HTTP protocol) |

**Workflow Nodes:**

| Node | Model | Purpose |
|------|-------|---------|
| Router | Claude 3.5 Haiku | Intent classification (place_search / simple / off_topic) |
| Place Search Agent | Claude 3.5 Haiku | ReAct reasoning + tool invocation |
| Simple Response | Claude 3.5 Haiku | Direct answer for greetings, thanks, off-topic |
| Reflection | Claude 3.5 Haiku | Quality evaluation, decides if more search is needed |
| Memory Hook | — | Saves user preferences to AgentCore Memory |

**Safety:** Bedrock Guardrail with HIGH-strength content filters, topic blocking (competitor services, illegal activities), and PII protection (anonymize email/phone, block SSN/credit card).

### UI (`place-finder-ui/`)

| Property | Value |
|----------|-------|
| Framework | Chainlit |
| Port | 8000 |
| Architecture | AMD64 |
| Deployment | AWS App Runner |

**Features:**
- Chat interface with settings panel (customer name)
- Browser geolocation with IP-based fallback
- Two connection modes: `local` (direct HTTP) and `aws` (boto3 InvokeAgentRuntime)

---

## Infrastructure Stacks (CDK)

All infrastructure is defined in `place-finder-infra/` using AWS CDK v2 (TypeScript).

### Stack Dependency Order

```
EcrStack
    |
    v
AgentCoreStack ──────────────────┐
    |                            |
    v                            |
GatewayStack ──────────┐        |
    |                  |        |
    v                  v        v
AgentStack ──────────────────────┐
    |                            |
    v                            v
UiStack
```

### Stack Resources

#### EcrStack
- 3 ECR repositories: `placefinder-mcp`, `placefinder-agent`, `placefinder-ui`
- Lifecycle: keep last 10 images, scan on push
- Removal policy: RETAIN

#### AgentCoreStack
- **Secrets Manager**: `placeFinder/google-api-key`, `placeFinder/openrouteservice-api-key`
- **AgentCore Memory**: `placeFinder_memory` with User Preference + Semantic strategies
- **Bedrock Prompts** (4): agent-scope, router, simple-response, reflection
- **Cognito**: User Pool + App Client (client_credentials flow, scope `placeFinder-api/mcp`)
- **AgentCore Runtime**: MCP protocol, JWT authorizer (Cognito), ARM64 container
- **IAM**: ECR pull, Secrets read, Memory access, Bedrock prompts, S3 vectors, CloudWatch

#### GatewayStack
- **Lambda**: OAuth2 credential provider custom resource
- **AgentCore Gateway**: MCP protocol, no client-side auth
- **Gateway Target**: Points to MCP Runtime, OAuth2 CLIENT_CREDENTIALS
- **IAM**: InvokeRuntime, OAuth token exchange, Secrets read

#### AgentStack
- **Bedrock Guardrail**: Content + topic + PII filters
- **AgentCore Runtime**: HTTP protocol, no auth, ARM64 container
- **IAM**: ECR pull, Bedrock InvokeModel, Guardrails, Memory, Gateway invoke, S3 vectors

#### UiStack
- **App Runner**: AMD64 container, 1 vCPU / 2 GB RAM, TCP health check
- **IAM**: ECR pull (access role), InvokeAgentRuntime (instance role)

---

## Connecting to the MCP Server

There are three ways to connect to the MCP server depending on your use case.

### Option 1: Via the MCP Gateway (no auth)

The Gateway is a public endpoint — no client-side authentication required.
It exposes **tools only** (no prompts or resources).

**MCP Inspector:**

```bash
npx @modelcontextprotocol/inspector
# Transport: Streamable HTTP
# URL: <Gateway URL from CDK output: placeFinder-GatewayStack.GatewayUrl>/mcp
# Click Connect
```

**curl:**

```bash
GATEWAY_URL="<your-gateway-url>"

# Initialize
curl -s -X POST "${GATEWAY_URL}/mcp" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
      "protocolVersion": "2025-03-26",
      "capabilities": {},
      "clientInfo": { "name": "test", "version": "1.0.0" }
    }
  }'

# List tools
curl -s -X POST "${GATEWAY_URL}/mcp" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}'

# Call a tool
curl -s -X POST "${GATEWAY_URL}/mcp" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{
    "jsonrpc": "2.0",
    "id": 3,
    "method": "tools/call",
    "params": {
      "name": "placeFinder-McpTarget___routing_geocode",
      "arguments": { "address": "Eiffel Tower, Paris" }
    }
  }'
```

> **Note:** The Gateway prepends `placeFinder-McpTarget___<namespace>_` to tool names.

### Option 2: Direct to the AgentCore Runtime (JWT auth)

Bypasses the Gateway. Gives **full MCP capabilities** — tools, prompts, and resources.
Requires a Cognito JWT token.

```bash
# Step 1: Get the Cognito client secret
CLIENT_SECRET=$(aws cognito-idp describe-user-pool-client \
  --user-pool-id <COGNITO_USER_POOL_ID> \
  --client-id <COGNITO_CLIENT_ID> \
  --query 'UserPoolClient.ClientSecret' \
  --output text)

# Step 2: Request a JWT
TOKEN=$(curl -s -X POST "<COGNITO_TOKEN_ENDPOINT>/oauth2/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "grant_type=client_credentials&client_id=<COGNITO_CLIENT_ID>&client_secret=${CLIENT_SECRET}&scope=placeFinder-api/mcp" \
  | jq -r '.access_token')

# Step 3: Connect
RUNTIME_URL="https://bedrock-agentcore.<REGION>.amazonaws.com/runtimes/<URL_ENCODED_RUNTIME_ARN>/invocations?qualifier=DEFAULT"

curl -s -X POST "${RUNTIME_URL}" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -H "Authorization: Bearer ${TOKEN}" \
  -d '{
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
      "protocolVersion": "2025-03-26",
      "capabilities": {},
      "clientInfo": { "name": "test", "version": "1.0.0" }
    }
  }'
```

> Tokens expire after 1 hour (3600 seconds).

### Option 3: Run locally (no auth, no AWS)

```bash
cd place-finder-mcp
cp .env.example .env
# Fill in API keys

docker build -t placefinder-mcp .
docker run -p 8000:8000 --env-file .env placefinder-mcp

# Connect
npx @modelcontextprotocol/inspector
# Transport: Streamable HTTP → URL: http://localhost:8000/mcp
```

### Connection Mode Comparison

| | Gateway | Runtime (direct) | Local |
|---|---|---|---|
| **Auth from client** | None | Cognito JWT (Bearer) | None |
| **Tools** | Yes | Yes | Yes |
| **Prompts** | No | Yes | Yes |
| **Resources** | No | Yes | Yes |
| **Tool name prefix** | `placeFinder-McpTarget___` | Original names | Original names |
| **Best for** | Production clients, external integrations | Testing deployed infra, prompt access | Development |

---

## Connecting to the Agent

### Option 1: Via the UI

Open the App Runner URL from the CDK output (`placeFinder-UiStack.UiServiceUrl`) in a browser.

### Option 2: Direct HTTP (local)

```bash
curl -s -X POST "http://localhost:8080/invocations" \
  -H "Content-Type: application/json" \
  -d '{
    "input": "Find me good restaurants near the Eiffel Tower",
    "session_id": "test-session-1",
    "customer_name": "Test User",
    "latitude": 48.8566,
    "longitude": 2.3522
  }'
```

### Option 3: Via boto3 (AWS mode)

```python
import boto3, json

client = boto3.client("bedrock-agentcore", region_name="us-east-2")

response = client.invoke_agent_runtime(
    agentRuntimeArn="<AGENT_RUNTIME_ARN>",
    body=json.dumps({
        "input": "What's the weather like in Tokyo?",
        "session_id": "my-session",
        "customer_name": "Demo User"
    }).encode(),
    contentType="application/json",
    accept="application/json"
)

print(json.loads(response["body"].read()))
```

---

## CDK Outputs Reference

After deployment, retrieve outputs with:

```bash
# All stacks
for STACK in EcrStack AgentCoreStack GatewayStack AgentStack UiStack; do
  echo "--- placeFinder-${STACK} ---"
  aws cloudformation describe-stacks \
    --stack-name "placeFinder-${STACK}" \
    --query "Stacks[0].Outputs[*].[OutputKey,OutputValue]" \
    --output table
done
```

Key outputs:

| Stack | Output | Description |
|-------|--------|-------------|
| AgentCoreStack | `RuntimeId` | MCP Runtime identifier |
| AgentCoreStack | `MemoryId` | AgentCore Memory identifier |
| AgentCoreStack | `CognitoClientId` | Cognito App Client ID |
| AgentCoreStack | `CognitoTokenEndpoint` | Cognito OAuth2 token URL |
| AgentCoreStack | `AgentScopePromptId` | Bedrock Prompt IDs (4 total) |
| GatewayStack | `GatewayId` | MCP Gateway identifier |
| GatewayStack | `GatewayUrl` | Public Gateway URL |
| GatewayStack | `GatewayTargetId` | Gateway Target identifier |
| AgentStack | `AgentRuntimeId` | Agent Runtime identifier |
| AgentStack | `GuardrailId` | Bedrock Guardrail identifier |
| UiStack | `UiServiceUrl` | App Runner URL for the UI |

---

## Observability

All services export telemetry via **OpenTelemetry** (AWS X-Ray distro):

| Signal | Exporter | Destination |
|--------|----------|-------------|
| Traces | OTLP/HTTP | AWS X-Ray via CloudWatch |
| Metrics | OTLP/HTTP | CloudWatch Metrics |
| Logs | OTLP/HTTP | CloudWatch Logs |

Each MCP tool is instrumented with the `@traced()` decorator, creating spans that flow through:

```
UI Request → Agent Runtime → MCP Gateway → MCP Runtime → [Tool Span] → External API
```

View traces in the AWS X-Ray console or CloudWatch ServiceLens.

---

## CI/CD Workflows

### Deploy (`deploy.yml`)

**Triggers:** Push to `main` (auto-detects changed paths) or manual dispatch.

**Jobs:**
1. **Detect Changes** — determines which components need deploying
2. **Deploy ECR** — ensures ECR repositories exist
3. **Build MCP/Agent/UI** — Docker builds + push to ECR (parallel)
4. **Deploy Stacks** — CDK deploy in dependency order
5. **Sync Gateway** — updates gateway target to pick up new tools
6. **Configure Secrets** — (manual only) sets API keys in Secrets Manager

### Destroy (`destroy.yml`)

**Trigger:** Manual dispatch only.

**Safety:** Requires typing `destroy` as confirmation.

**Options:**
- Scope: `all`, or individual stacks (`ui-only`, `agent-only`, `gateway-only`, `agentcore-only`, `ecr-only`)
- Optionally delete all ECR images before removing repositories

Stacks are destroyed in reverse dependency order: UI → Agent → Gateway → AgentCore → ECR.
