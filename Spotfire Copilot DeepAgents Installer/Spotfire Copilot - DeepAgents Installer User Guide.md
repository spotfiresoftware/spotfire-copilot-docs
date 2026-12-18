# Spotfire Copilot - DeepAgents Installer User Guide

The installer deploys the **Spotfire Copilot DeepAgents (OSS) server**, the Ecosystem Agent Server that hosts the built-in A2A agents, from two settings files:

| Platform | `DEPLOY_PLATFORM` | Deploys with |
|---|---|---|
| Docker Compose (single host) | `compose` | `docker compose` |
| Kubernetes | `kubernetes` | Helm chart `copilot-deepagents-server-oss-stack` |
| AWS ECS / Fargate | `ecs` | AWS CLI |
| Azure Container Apps | `aca` | Azure CLI |

It is separate from the Orchestrator installer and can be run on its own.

> **Not covered:** MCP servers (deploy them with their own guides under [mcp-servers](../Spotfire%20Copilot%20Agent%20Registry%20-%20Ecosystem%20Agents/mcp-servers/README.md)), automatic agent registration, and the Licensed image.

---

## 1. Quick start

```bash
cp deepagents.env.example deepagents.env   # server settings: model, agents, tokens
cp platform.env.example platform.env       # where and how to deploy
# edit both files
./install.sh
```

Guided setup, which asks the questions and saves the answers to both files:

```bash
./install.sh --interactive
```

Windows (PowerShell 5.1 or 7):

```powershell
.\install.ps1 -Interactive
.\install.ps1
```

The only prerequisite is Python 3.9 or later, plus the platform tools listed in section 4.

The installer:

1. Validates both files and lists every problem at once, before changing anything.
2. Runs pre-flight checks: tools, cloud or cluster sign-in, image and chart access.
3. Generates the A2A bearer token if `A2A_BEARER_TOKENS` is empty, and saves it to `deepagents.env`.
4. Deploys the server. Postgres and Redis are deployed alongside it when you have none of your own.
5. Prints the deployment status and exits.

Re-runs are safe. The token, the Postgres password and the data are reused.

---

## 2. Files

| File | Edited by | Purpose |
|---|---|---|
| `deepagents.env` | You | The DeepAgents server's own settings, passed to the container as-is |
| `platform.env` | You | Installer-only settings: platform, image tag, registry token, cloud resources |
| `generate_a2a_token.py` | - | Generates the A2A bearer token (`python generate_a2a_token.py`) |
| `versions.json` | Spotfire | Default image tag / chart version and approved combinations |
| `agents.json` | Spotfire | The built-in agents and their env prefixes |
| `deploy/server.env` | Installer | The environment the server receives (contains secrets) |
| `deploy/docker-compose.yml`, `deploy/kubernetes-values.json`, `deploy/ecs-task-definition.json`, `deploy/aca-app.json` | Installer | Platform files; the cloud files hold no secret values |
| `deploy/install.log` | Installer | Run log, secrets masked |

Both env files are data, not scripts: `KEY=VALUE` lines, read literally, never executed.

---

## 3. Server settings (`deepagents.env`)

### 3.1 Model (required)

`DEEPAGENTS_MODEL` uses the format `provider:model`, plus that provider's credentials:

| Provider | `DEEPAGENTS_MODEL` | Credentials |
|---|---|---|
| Azure OpenAI | `azure_openai:<deployment>` | `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `OPENAI_API_VERSION` |
| OpenAI | `openai:gpt-5.1` | `OPENAI_API_KEY` |
| Anthropic | `anthropic:<model>` | `ANTHROPIC_API_KEY` |
| AWS Bedrock | `bedrock_converse:<model-id>` | `AWS_REGION`; keys optional (IAM role / IRSA preferred) |
| Google Gemini | `google_genai:<model>` | `GOOGLE_API_KEY` |
| Ollama / gateway | `openai:<model>` | `OPENAI_BASE_URL` (+ `OPENAI_API_KEY`) |

To route model calls through agentgateway or LiteLLM, set `OPENAI_BASE_URL`. To give one agent a different model, set `<PREFIX>_DEEPAGENTS_MODEL`.

### 3.2 A2A authentication

`A2A_AUTH_MODE=bearer` (default). Leave `A2A_BEARER_TOKENS` empty and the installer generates the token and saves it to the file. `A2A_AUTH_PUBLIC_CARD=true` keeps agent cards readable without the token, because the Orchestrator fetches the card unauthenticated when you register an agent. To replace the token, run `./install.sh --rotate-token`, then update the token on every registered agent.

### 3.3 Postgres and Redis

| `deepagents.env` | Result |
|---|---|
| `POSTGRES_URL` / `REDIS_URL` set | Your own database / cache is used |
| Not set | The installer runs Postgres 16 and Redis 7 containers next to the server |

When the installer runs Postgres, it generates the password and saves it in `platform.env` as `DEEPAGENTS_POSTGRES_PASSWORD`. Where the data is stored depends on the platform:

- **Docker Compose:** a Docker volume.
- **Kubernetes:** a persistent volume.
- **ECS:** an existing EFS file system, if `ECS_EFS_FILE_SYSTEM_ID` is set.
- **Container Apps:** an NFS Azure Files storage, if `ACA_STORAGE_NAME` is set.

Without storage on ECS or Container Apps, conversation history is lost when the container is replaced. The installer warns about this.

### 3.4 Agents (all disabled by default)

Every agent has a commented block in section 5 of the file. To enable an agent, uncomment its `<PREFIX>_MCP_SERVER_URL` and, if needed, its token. The installer sets `AGENTS_ENABLED` to exactly those agents. To choose the list yourself, set `AGENTS_ENABLED`. With no agent configured, the installer stops with a message instead of starting empty agents.

| Agent | Prefix |
|---|---|
| `osdu_agent` | `OSDU` |
| `dv_agent` | `DV` |
| `sf_lib_md_agent` | `SFLIB` |
| `sf_lic_agent` | `SFLIC` |
| `tavily_agent` | `TAVILY` |
| `milvus_agent` | `MILVUS` |
| `ddr_agent` | `DDR` |
| `databricks_genie_agent` | `GENIE` |
| `snowflake_agent` | `SNOWFLAKE` |
| `support_agent` | `SUPPORT` |
| `graphrag_agent` | `GRAPHRAG` |
| `semantica_oil_gas_agent` | `SEMANTICA_OILGAS` |
| `auto_ontology_agent` | `AUTO_ONTOLOGY` |

`MCP_BEARER_TOKEN` is a fallback token used for every agent that has no token of its own. The Keycloak settings (per-user authorization) are optional and commented out.

### 3.5 Your own domain agents (overlay)

On Docker Compose and Kubernetes you can add your own agents without building a new image:

1. Set `OVERLAY_DIR` in `platform.env` to a folder containing `agents.yaml` and `packs/...`.
2. Uncomment `AGENTS_OVERLAY_MANIFEST` in `deepagents.env`.
3. Add each new agent's `<PREFIX>_MCP_SERVER_URL`.

See [Adding Domain Agents via Overlay](../Spotfire%20Copilot%20Agent%20Registry%20-%20Ecosystem%20Agents/agent-server-deployment/Spotfire%20Copilot%20-%20Adding%20Domain%20Agents%20via%20Overlay%20Guide.md).

### 3.6 `PUBLIC_BASE_URL`

Leave this unset. The address the server advertises in its agent cards is then `localhost`, so the Orchestrator falls back to the address you registered. Only set it to an address the Orchestrator can actually reach.

---

## 4. Platform settings (`platform.env`)

| Setting | Notes |
|---|---|
| `DEPLOY_PLATFORM` | `compose`, `kubernetes`, `ecs` or `aca`; blank = ask |
| `IMAGE_TAG` | Default `1.0.9` |
| `REGISTRY_USERNAME` / `REGISTRY_PASSWORD` | Pull token from Spotfire Support (required for ECS and Container Apps) |

| Platform | Tools | Key settings |
|---|---|---|
| Docker Compose | Docker with Compose v2 | `DEEPAGENTS_HOST_PORT` (8000), `DEEPAGENTS_HOST_BIND`, `PUBLIC_HOSTNAME`, `OVERLAY_DIR` |
| Kubernetes | `kubectl`, Helm 3.8+ | `K8S_NAMESPACE`, `K8S_RELEASE_NAME`, `K8S_CHART_VERSION` (0.3.5), `K8S_REPLICAS`, `K8S_INGRESS_CLASS` (`none` / `nginx` / `alb`), `K8S_INGRESS_HOST`, storage sizes |
| AWS ECS | AWS CLI v2 | `AWS_REGION`, `ECS_CLUSTER`, `ECS_SUBNETS`, `ECS_SECURITY_GROUPS`, optional EFS, `ECS_SERVICE_CONNECT_NAMESPACE` and/or `ECS_TARGET_GROUP_ARN` |
| Container Apps | Azure CLI + `containerapp` extension | `AZURE_RESOURCE_GROUP`, `ACA_ENVIRONMENT`, `ACA_INGRESS` (`internal` / `external`), optional `ACA_STORAGE_NAME`, optional Key Vault |

How secrets are stored on each platform:

- **Kubernetes:** the server environment goes into the Secret `<release>-env`, referenced by the chart through `secret.existingSecretName`.
- **ECS:** AWS Secrets Manager, under `<ECS_SECRETS_PREFIX>/server` and `/registry`.
- **Container Apps:** Container App secrets, or Key Vault if `ACA_KEYVAULT_NAME` is set.

On ECS and Container Apps, Postgres and Redis run as extra containers in the same task / app. They are reached at `localhost`, so the server is limited to one replica. Set `POSTGRES_URL` and `REDIS_URL` in `deepagents.env` to scale out.

---

## 5. After deploying

The installer prints the platform status and the server's address. Register each enabled agent in the **Admin Console → Agents → Register**:

- **Agent address:** `<server address>/a2a/<agent_id>`, for example `http://deepagents:8000/a2a/osdu_agent`
- **Auth type:** bearer
- **Token:** the value of `A2A_BEARER_TOKENS` in `deepagents.env`

---

## 6. Command reference

| Bash | PowerShell | Purpose |
|---|---|---|
| `--interactive` | `-Interactive` | Guided questionnaire |
| `--platform X` | `-Platform X` | Override `DEPLOY_PLATFORM` |
| `--env-file F` / `--platform-file F` | `-EnvFile F` / `-PlatformFile F` | Other settings files |
| `--output-dir D` | `-OutputDir D` | Generated files (default `deploy/`) |
| `--validate-only` | `-ValidateOnly` | Validation and pre-flight checks only |
| `--render-only` | `-RenderOnly` | Write files, do not deploy |
| `--yes` | `-Yes` | No confirmation prompt |
| `--rotate-token` | `-RotateToken` | Replace the A2A bearer token |
| `--allow-unlisted-versions` | `-AllowUnlistedVersions` | Accept an image/chart pair not in `versions.json` |

Exit codes: `0` success, `1` deployment failed, `2` invalid configuration, `3` pre-flight check failed.

---

## 7. Moving from the legacy ecosystem script

The variable names in `deepagents.env` are the ones the server reads, so an existing `agent-server-deployment/.env` can be copied in unchanged. Two settings move to `platform.env`:

- `AGENT_IMAGE_REF` becomes `IMAGE_TAG`.
- The registry login becomes `REGISTRY_USERNAME` / `REGISTRY_PASSWORD`.

On Docker Compose, the service and volume names match the legacy stack, so existing Postgres data is reused. Keep the original Postgres password: set `DEEPAGENTS_POSTGRES_PASSWORD` in `platform.env` to it (the legacy stack used `postgres`).
