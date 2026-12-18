# Spotfire Copilot - Installer User Guide

The installer deploys the **Spotfire Copilot Orchestrator** and **Admin Console** from one configuration on any of these platforms:

| Platform | `DEPLOY_PLATFORM` | Deploys with |
|---|---|---|
| Docker Compose (single host) | `compose` | `docker compose` |
| Kubernetes (AKS, EKS, GKE, ...) | `kubernetes` | Helm chart `orchestrator-stack` |
| AWS ECS / Fargate | `ecs` | AWS CLI |
| Azure Container Apps | `aca` | Azure CLI |

The same validation, credential handling, deployment and verification logic runs on Linux, macOS and Windows.

> **Not covered yet:** RAG / vector databases, the Data Loader, the Agent Registry, the DeepAgents server, MCP servers and the Spotfire client extension. Settings for ecosystem agents appear in `copilot.env.example` as commented placeholders only. Continue to use the [Backend Deployment Scripts](../Spotfire%20Copilot%20Deployment%20Scripts/Spotfire%20Copilot%20-%20Backend%20Deployment%20Scripts%20User%20Guide.md) for those components.

---

## 1. Quick start

**Experienced administrator** - edit the two settings files, then run:

```bash
cp copilot.env.example copilot.env      # application settings
cp platform.env.example platform.env    # platform settings
# edit both files
./install.sh
```

**New customer** - answer a guided questionnaire that explains each setting and saves your answers:

```bash
./install.sh --interactive
```

**Windows (PowerShell 5.1 or 7):**

```powershell
.\install.ps1 -Interactive
.\install.ps1
```

The installer:

1. Reads `copilot.env` and `platform.env` (asks for the platform if `DEPLOY_PLATFORM` is blank).
2. Validates every setting and reports **all** problems at once, before changing anything.
3. Runs pre-flight checks: required tools, cluster / cloud sign-in, image and chart access, version compatibility and database connectivity.
4. Generates or reuses credentials.
5. Writes `deploy/orchestrator.env` and `deploy/admin-console.env`.
6. Deploys, then verifies the services and prints their URLs and a pass/fail report.

Re-running is safe. Existing credentials and data are reused, and only changed settings are applied.

---

## 2. Prerequisites

| | All platforms | Docker Compose | Kubernetes | AWS ECS | Azure Container Apps |
|---|---|---|---|---|---|
| Python 3.9+ | Yes | | | | |
| Tools | | Docker Engine / Desktop with Compose v2 | `kubectl`, Helm 3.8+ | AWS CLI v2, signed in | Azure CLI + `containerapp` extension, signed in |
| Existing infrastructure | | | Cluster access (namespace is created if missing) | ECS cluster, subnets, security groups | Resource group, Container Apps environment |
| PostgreSQL | Existing, **or** created by the installer | Can be created | Can be created | Existing (e.g. Amazon RDS) | Existing (e.g. Azure Database for PostgreSQL) |
| Registry token | From Spotfire Support | Optional if the host is already logged in | Optional if the pull Secret exists | Required | Required |

The wrappers create a private Python virtual environment in `.venv/` and install the only dependency (`bcrypt`) on first run.

---

## 3. Files

| File | Edited by | Purpose |
|---|---|---|
| `copilot.env.example` / `copilot.env` | You | Application settings: release, credentials, PostgreSQL, LLM, Orchestrator, Admin Console |
| `platform.env.example` / `platform.env` | You | Platform settings: `DEPLOY_PLATFORM` and one section per platform |
| `versions.json` | Spotfire | Default image tag / chart version and approved combinations |
| `generate_credentials.py` | Spotfire | Official credential generator used by the installer |
| `deploy/orchestrator.env` | Installer | Generated Orchestrator environment (contains secrets) |
| `deploy/admin-console.env` | Installer | Generated Admin Console environment (contains secrets) |
| `deploy/initial-credentials.txt` | Installer | Plaintext admin password and OAuth2 client secret, written only when generated |
| `deploy/docker-compose.yml`, `deploy/kubernetes-values.json`, `deploy/ecs-task-*.json`, `deploy/aca-*.json` | Installer | Platform files. Cloud files contain no secret values |
| `deploy/install.log` | Installer | Log of every run, with secrets redacted |
| `deploy/backups/<timestamp>/` | Installer | Previous generated files, kept on every run |

All files containing secrets are created readable by the current user only. `copilot.env`, `platform.env` and `deploy/` are excluded from git.

**The env files are data, not scripts.** Each line is `KEY=VALUE`, values are read literally (quotes optional), and `$VARIABLES` or `$(commands)` are never expanded or executed.

---

## 4. Application settings (`copilot.env`)

### 4.1 Release and registry

| Key | Default | Notes |
|---|---|---|
| `IMAGE_TAG` | `2.3.8` | Orchestrator and Admin Console run the same image |
| `REGISTRY_SERVER` | `copilotoci.azurecr.io` | |
| `IMAGE_REPOSITORY` | `spotfirecopilot/llm-orchestrator` | |
| `REGISTRY_USERNAME` / `REGISTRY_PASSWORD` | | Pull token from Spotfire Support |

### 4.2 Credentials

The Orchestrator and Admin Console need these values:

| Value | Used for | Deployed to |
|---|---|---|
| `SECRET_KEY` | Signing tokens and Admin Console -> Orchestrator calls | Both services (always identical) |
| `HASHED_ADMIN_PASSWORD` | Admin Console sign-in as user `admin` | Orchestrator |
| `OAUTH2_CLIENT_ID` / `OAUTH2_CLIENT_SECRET_HASH` | Spotfire -> Orchestrator OAuth2 client | Orchestrator |

`CREDENTIALS_SOURCE` controls where they come from. The guided setup asks this as *"Do you already have Spotfire Copilot credentials from a secret manager or your security team?"*

| `CREDENTIALS_SOURCE` | Behaviour |
|---|---|
| `generate` (default) | Generated with `generate_credentials.py` on the first run. They are written to the env files, stored in the platform secret store, and reused on every later run. The plaintext admin password and OAuth2 client secret are shown once and saved to `deploy/initial-credentials.txt`. |
| `provided` | You set `SECRET_KEY`, `OAUTH2_CLIENT_ID`, plus `ADMIN_PASSWORD` **or** `HASHED_ADMIN_PASSWORD`, plus `OAUTH2_CLIENT_SECRET` **or** `OAUTH2_CLIENT_SECRET_HASH`. Plaintext values are bcrypt-hashed. An existing hash is kept while it still matches. |
| `external` | Values stay in your secret store and are only referenced (`EXTERNAL_CREDENTIALS_REF`): a Kubernetes Secret name, an AWS Secrets Manager ARN, or an Azure Key Vault name. Not available for Docker Compose. |

**Rotating credentials** (generate mode only):

```bash
./install.sh --rotate-credentials admin          # new admin password
./install.sh --rotate-credentials oauth          # new OAuth2 client secret (same client ID)
./install.sh --rotate-credentials secret-key     # new SECRET_KEY - signs everyone out
./install.sh --rotate-credentials all
```

```powershell
.\install.ps1 -RotateCredentials admin
```

The Orchestrator detects a changed hash at start-up and resets the admin password or client secret. After rotating `oauth`, update the client secret in Spotfire.

If `deploy/` is lost, the installer recovers the existing credentials from the platform secret store (Kubernetes Secret, AWS Secrets Manager or Container App secrets) instead of generating new ones.

### 4.3 PostgreSQL

| Key | Default | Notes |
|---|---|---|
| `POSTGRES_HOST` | | Host name or IP. On Docker Compose, use `host.docker.internal` for a database on the same machine |
| `POSTGRES_PORT` | `5432` | |
| `POSTGRES_DB` / `POSTGRES_USER` | `orchestrator` | |
| `POSTGRES_PASSWORD` | | Special characters are URL-encoded automatically |
| `POSTGRES_SSLMODE` | `require` | `disable`, `allow`, `prefer`, `require`, `verify-ca` or `verify-full` |
| `POSTGRES_CREATE` | `false` | `true` = the installer creates PostgreSQL (Compose and Kubernetes only) |

- **You have a database:** fill in the connection values.
- **You do not have one:** set `POSTGRES_CREATE=true`, or answer *No* in the guided setup and accept the offer to create one. The installer generates a password and saves `POSTGRES_HOST`, `POSTGRES_PASSWORD`, `POSTGRES_SSLMODE` and `POSTGRES_CREATE` back to `copilot.env`.
  - On Docker Compose, the data is kept in the volume `<COMPOSE_PROJECT_NAME>_postgres_data`. This is the same volume name the legacy scripts used, so existing data is reused.
  - On Kubernetes, the data is kept in a persistent volume of `K8S_POSTGRES_SIZE`.
- **AWS ECS / Azure Container Apps** need an existing database, for example Amazon RDS for PostgreSQL or Azure Database for PostgreSQL - Flexible Server.

The installer turns these values into `DATABASE_URL` (asyncpg, `?ssl=`) and `SYNC_DATABASE_URL` (psycopg2, `?sslmode=`), and writes identical values to both services.

### 4.4 LLM provider and model

| `LLM_PROVIDER` | Required keys |
|---|---|
| `azure_openai` | `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_VERSION`. `LLM_MODEL` is the deployment name |
| `openai` | `OPENAI_API_KEY` (optional `OPENAI_API_BASE`) |
| `aws_bedrock` | `AWS_BEDROCK_REGION`. Access keys are optional; prefer an IAM role (`ECS_TASK_ROLE_ARN` on ECS, IRSA on EKS) |
| `vertex_ai` | `VERTEX_PROJECT_ID`, `VERTEX_LOCATION`, `VERTEX_CREDENTIALS_FILE`. Docker Compose and Kubernetes only |
| `gemini` | `GEMINI_API_KEY` |
| `nvidia_nim` | `NVIDIA_API_KEY`, `NVIDIA_BASE_URL` |
| `ollama` | `OLLAMA_BASE_URL` (testing only) |

`LLM_MODEL` is used for every task category. To override one category, set `LLM_<FAST|LARGE|VISION|CODE|REASONING>_MODEL` and, optionally, `..._TEMPERATURE`. The installer translates these into the provider-specific variables the Orchestrator expects (for example `AZURE_FAST_MODEL`). It also sets `OPENAI_GPT5_COMPATIBLE=true` for GPT-5 and o-series models.

### 4.5 Orchestrator and Admin Console

| Key | Default |
|---|---|
| `LOG_LEVEL` | `INFO` |
| `ACCESS_TOKEN_EXPIRE_DAYS` | `30` |
| `CORS_ALLOWED_ORIGINS` | Derived from the Admin Console URL when known |
| `ADMIN_CONSOLE_ENABLED` | `true` |
| `HIDE_CONVERSATION_CONTENT` | (chart / image default) |

---

## 5. Platform settings (`platform.env`)

Fill in `DEPLOY_PLATFORM` and only the section for that platform.

### 5.1 Docker Compose

| Key | Default |
|---|---|
| `COMPOSE_PROJECT_NAME` | `spotfire-copilot` |
| `ORCHESTRATOR_HOST_PORT` / `ADMIN_CONSOLE_HOST_PORT` | `8080` / `8081` |
| `POSTGRES_HOST_PORT` | `5432` (bound to `127.0.0.1` only) |
| `PUBLIC_HOSTNAME` | `localhost` (used in the printed URLs) |

To manage the stack afterwards: `docker compose -p <project> -f deploy/docker-compose.yml ps | logs | restart`.

### 5.2 Kubernetes

| Key | Default | Notes |
|---|---|---|
| `K8S_CONTEXT` | current context | |
| `K8S_NAMESPACE` | `spotfire-copilot` | Created if missing |
| `K8S_RELEASE_NAME` | `orchestrator` | |
| `K8S_CHART` / `K8S_CHART_VERSION` | `oci://copilotoci.azurecr.io/spotfirecopilot/orchestrator-stack` / `0.3.5` | Must be an approved pair in `versions.json` |
| `K8S_IMAGE_PULL_SECRET` | `orchestrator-acr-pull` | Created from the registry token when set |
| `K8S_ORCHESTRATOR_REPLICAS` / `K8S_ADMIN_CONSOLE_REPLICAS` | `2` / `1` | |
| `K8S_INGRESS_CLASS` | `none` | `none`, `nginx` or `alb` |
| `K8S_ORCHESTRATOR_HOST` / `K8S_ADMIN_CONSOLE_HOST` | | Required with an ingress |
| `K8S_ORCHESTRATOR_TLS_SECRET` / `K8S_ADMIN_CONSOLE_TLS_SECRET` | | Existing TLS Secrets (NGINX) |
| `K8S_POSTGRES_STORAGE_CLASS` / `K8S_POSTGRES_SIZE` | cluster default / `20Gi` | Installer-created PostgreSQL |

**How configuration reaches the pods.** The chart gives each service one ConfigMap and one Secret, loaded with `envFrom`:

| | Orchestrator | Admin Console |
|---|---|---|
| ConfigMap (non-secret) | Chart `config.*` values from `orchestrator.env` | Chart `config.*` values from `admin-console.env` |
| Secret | `copilot-orchestrator` (created by the installer) | `copilot-admin-console` (created by the installer) |

The installer creates both Secrets with `kubectl apply` from memory, so no secret values file is written to disk. It then runs `helm upgrade --install --wait` with `deploy/kubernetes-values.json`, which contains no secrets. A configuration checksum annotation restarts the pods whenever a value changes.

With `K8S_INGRESS_CLASS=none`, use the printed `kubectl port-forward` commands to reach the services. Health checks always use a temporary port-forward, so they work before DNS is set up.

### 5.3 AWS ECS / Fargate

| Key | Default | Notes |
|---|---|---|
| `AWS_PROFILE` | default credentials | |
| `AWS_REGION`, `ECS_CLUSTER`, `ECS_SUBNETS`, `ECS_SECURITY_GROUPS` | | Must exist |
| `ECS_SERVICE_PREFIX` | `spotfire-copilot` | Services `<prefix>-orchestrator`, `<prefix>-admin-console` |
| `ECS_ASSIGN_PUBLIC_IP` | `DISABLED` | |
| `ECS_EXECUTION_ROLE_ARN` | created: `<prefix>-ecs-exec-role` | A provided role must be able to read the secrets below |
| `ECS_TASK_ROLE_ARN` | | Required for Bedrock without access keys |
| `ECS_TASK_CPU` / `ECS_TASK_MEMORY` / `ECS_DESIRED_COUNT` | `1024` / `2048` / `1` | |
| `ECS_SECRETS_PREFIX` | `spotfire-copilot` | |
| `ECS_SERVICE_CONNECT_NAMESPACE` | | Existing Cloud Map namespace; lets the Admin Console reach `http://orchestrator:8080` |
| `ECS_ORCHESTRATOR_INTERNAL_URL` | | Alternative to Service Connect |
| `ECS_ORCHESTRATOR_TARGET_GROUP_ARN` / `ECS_ADMIN_CONSOLE_TARGET_GROUP_ARN` | | Existing ALB target groups (type `ip`) |
| `ORCHESTRATOR_PUBLIC_URL` / `ADMIN_CONSOLE_PUBLIC_URL` | | Used for HTTP checks and the report |

Secrets are stored as JSON in AWS Secrets Manager (`<prefix>/orchestrator`, `<prefix>/admin-console`, `<prefix>/registry`). Task definitions reference them with `valueFrom` and contain no secret values. Secret values are passed to the AWS CLI through temporary owner-only files, never on the command line.

### 5.4 Azure Container Apps

| Key | Default | Notes |
|---|---|---|
| `AZURE_SUBSCRIPTION` | current `az` account | |
| `AZURE_RESOURCE_GROUP`, `ACA_ENVIRONMENT` | | Must exist |
| `ACA_APP_PREFIX` | `spotfire-copilot` | Apps `<prefix>-orchestrator`, `<prefix>-admin-console` |
| `ACA_INGRESS` | `external` | `internal` for VNet-only access |
| `ACA_CPU` / `ACA_MEMORY` / `ACA_MIN_REPLICAS` / `ACA_MAX_REPLICAS` | `1.0` / `2Gi` / `1` / `3` | |
| `ACA_KEYVAULT_NAME` + `ACA_IDENTITY_RESOURCE_ID` | | Store secrets in Key Vault (identity needs *Key Vault Secrets User*) instead of Container App secrets |

The Admin Console reaches the Orchestrator inside the environment at `http://<prefix>-orchestrator`.

---

## 6. Command reference

| Bash | PowerShell | Purpose |
|---|---|---|
| `--interactive` | `-Interactive` | Guided questionnaire; saves answers, then optionally deploys |
| `--platform X` | `-Platform X` | Override `DEPLOY_PLATFORM` |
| `--env-file F` / `--platform-file F` | `-EnvFile F` / `-PlatformFile F` | Use other settings files |
| `--output-dir D` | `-OutputDir D` | Generated files (default `deploy/`) |
| `--validate-only` | `-ValidateOnly` | Validation and pre-flight checks only; changes nothing |
| `--render-only` | `-RenderOnly` | Write the generated files but do not deploy |
| `--yes` | `-Yes` | Do not ask before deploying (CI / automation) |
| `--rotate-credentials ...` | `-RotateCredentials ...` | `admin`, `oauth`, `secret-key`, `all` |
| `--skip-db-check` | `-SkipDbCheck` | Skip the PostgreSQL connectivity check |
| `--skip-health-check` | `-SkipHealthCheck` | Skip post-deployment verification |
| `--allow-unlisted-versions` | `-AllowUnlistedVersions` | Accept an image/chart pair not in `versions.json` |

Exit codes: `0` success, `1` deployment or verification failed, `2` invalid configuration, `3` pre-flight check failed.

---

## 7. Verification

After deploying, the installer reports each check as `PASS`, `FAIL`, `WARN` or `SKIP`:

| Check | Compose | Kubernetes | ECS | ACA |
|---|---|---|---|---|
| Containers / pods / services healthy | Yes | Rollout status | Service stable | Revision healthy |
| Orchestrator API (`GET /`) | Yes | Port-forward | `ORCHESTRATOR_PUBLIC_URL` | External ingress |
| Admin Console (`GET /health`) | Yes | Port-forward | `ADMIN_CONSOLE_PUBLIC_URL` | External ingress |
| Admin Console -> Orchestrator internal call | Yes | Yes | - | - |
| Admin sign-in (confirms shared `SECRET_KEY` and database) | Yes | Yes | With public URL | External ingress |
| OAuth2 client token (`POST /client/token`) | Yes | Yes | With public URL | External ingress |

The sign-in and token checks need the plaintext credentials, which are only available on the machine that generated them.

---

## 8. Upgrades and re-runs

- **Upgrade:** change `IMAGE_TAG` (and `K8S_CHART_VERSION` on Kubernetes), then run the installer again. Credentials, the database and volumes are kept, and previous generated files are copied to `deploy/backups/`.
- **Change a setting:** edit `copilot.env` / `platform.env` and run again. Only affected services restart.
- Nothing is ever deleted: no volumes, databases, namespaces, secrets or cloud resources.

---

## 9. Troubleshooting

| Symptom | Fix |
|---|---|
| `POSTGRES_HOST is required` | Fill in your database, or set `POSTGRES_CREATE=true` (Compose / Kubernetes) |
| `PostgreSQL volume ... already exists, but no POSTGRES_PASSWORD was configured` | Set `POSTGRES_PASSWORD` to the password the volume was created with (from the old `.env.orchestrator`) |
| `Image ...: access denied` | Check `REGISTRY_USERNAME` / `REGISTRY_PASSWORD` |
| `Image X with chart Y is not an approved combination` | Use a pair listed in `versions.json`, or `--allow-unlisted-versions` |
| Container / pod not healthy | The report shows the last log lines; see `deploy/install.log` and the platform logs |
| `PostgreSQL ... is not reachable from this machine` (warning) | Expected for private databases on cloud platforms; the services must be able to reach it |
| Lost the admin password | `./install.sh --rotate-credentials admin` |

---

## 10. Moving from the legacy deployment scripts

1. Copy the values from your existing `.env.orchestrator` into `copilot.env`: PostgreSQL settings, LLM keys and models.
2. To keep the current credentials, set `CREDENTIALS_SOURCE=provided` and copy `SECRET_KEY`, `HASHED_ADMIN_PASSWORD`, `OAUTH2_CLIENT_ID` and `OAUTH2_CLIENT_SECRET_HASH`.
3. Docker Compose: use the same `COMPOSE_PROJECT_NAME` and the original `POSTGRES_PASSWORD`, so the existing PostgreSQL volume is reused.
4. Run `./install.sh --validate-only`, then `./install.sh`.
