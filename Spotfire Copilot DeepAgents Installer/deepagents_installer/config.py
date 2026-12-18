"""DeepAgents server settings (deepagents.env) + deployment settings (platform.env)."""

import json
import os
import re

from . import envfile

INSTALLER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PLATFORMS = {
    "compose": "Docker Compose (single host)",
    "kubernetes": "Kubernetes (Helm chart copilot-deepagents-server-oss-stack)",
    "ecs": "AWS ECS / Fargate",
    "aca": "Azure Container Apps",
}
PLATFORM_ALIASES = {"docker-compose": "compose", "docker": "compose", "k8s": "kubernetes", "helm": "kubernetes",
                    "aws-ecs": "ecs", "fargate": "ecs", "azure-aca": "aca", "azure": "aca"}

PG_IMAGE = "public.ecr.aws/docker/library/postgres:16"
REDIS_IMAGE = "public.ecr.aws/docker/library/redis:7-alpine"
PG_DB = "deepagents_checkpoints"
PG_USER = "postgres"

DEFAULTS = {
    "IMAGE_TAG": None,  # versions.json
    "REGISTRY_SERVER": "copilotoci.azurecr.io",
    "IMAGE_REPOSITORY": "spotfirecopilot/copilot-deepagents-server-oss",
    "A2A_AUTH_MODE": "bearer",
    "COMPOSE_PROJECT_NAME": "deepagents-oss",
    "DEEPAGENTS_HOST_PORT": "8000",
    "DEEPAGENTS_HOST_BIND": "0.0.0.0",
    "PUBLIC_HOSTNAME": "localhost",
    "K8S_NAMESPACE": "deepagents-oss",
    "K8S_RELEASE_NAME": "deepagents-oss",
    "K8S_CHART": "oci://copilotoci.azurecr.io/spotfirecopilot/copilot-deepagents-server-oss-stack",
    "K8S_CHART_VERSION": None,  # versions.json
    "K8S_IMAGE_PULL_SECRET": "copilot-deepagents-server-oss-acr-pull",
    "K8S_REPLICAS": "2",
    "K8S_INGRESS_CLASS": "none",
    "K8S_POSTGRES_SIZE": "20Gi",
    "K8S_REDIS_SIZE": "5Gi",
    "ECS_SERVICE_NAME": "deepagents",
    "ECS_ASSIGN_PUBLIC_IP": "DISABLED",
    "ECS_TASK_CPU": "2048",
    "ECS_TASK_MEMORY": "4096",
    "ECS_DESIRED_COUNT": "1",
    "ECS_SECRETS_PREFIX": "deepagents",
    "ACA_APP_NAME": "deepagents",
    "ACA_INGRESS": "internal",
    "ACA_CPU": "2.0",
    "ACA_MEMORY": "4Gi",
    "ACA_REPLICAS": "1",
}

# Model providers the installer validates; other LangChain providers are passed through.
PROVIDER_KEYS = {
    "azure_openai": ["AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "OPENAI_API_VERSION"],
    "azure-openai": ["AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "OPENAI_API_VERSION"],
    "openai": ["OPENAI_API_KEY"],
    "anthropic": ["ANTHROPIC_API_KEY"],
    "google_genai": ["GOOGLE_API_KEY"],
    "bedrock_converse": ["AWS_REGION"],
    "bedrock": ["AWS_REGION"],
}

_SECRET_EXACT = {"POSTGRES_URL", "REDIS_URL", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
                 "POSTGRES_PASSWORD"}
_SECRET_SUFFIX = ("_API_KEY", "_API_KEYS", "_TOKEN", "_TOKENS", "_SECRET", "_PASSWORD", "_CLIENT_SECRET")
TAG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")
AGENT_ID_RE = re.compile(r"^[a-z0-9_]+$")


def is_secret(key):
    return key in _SECRET_EXACT or key.endswith(_SECRET_SUFFIX)


def csv(value):
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def _load_json(name):
    with open(os.path.join(INSTALLER_DIR, name), "r", encoding="utf-8") as handle:
        return json.load(handle)


class Config:
    """deepagents.env (server) + platform.env (installer) + defaults."""

    def __init__(self, server_path, platform_path):
        self.server_path = server_path
        self.platform_path = platform_path
        self.server = envfile.load_optional(server_path)
        self.platform_values = envfile.load_optional(platform_path)
        self.versions = _load_json("versions.json")
        self.catalog = _load_json("agents.json")["agents"]
        self.overrides = {}
        self.allow_unlisted = False

    def get(self, key, default=None):
        sources = (self.overrides,) if key in self.overrides else (self.platform_values, self.server)
        for source in sources:
            value = source.get(key)
            if value not in (None, ""):
                return value
        fallback = DEFAULTS.get(key)
        if key == "IMAGE_TAG" and not fallback:
            fallback = self.versions["default_image_tag"]
        if key == "K8S_CHART_VERSION" and not fallback:
            fallback = self.versions["default_chart_version"]
        return fallback if fallback is not None else default

    def set(self, key, value):
        self.overrides[key] = value

    def flag(self, key):
        return str(self.get(key, "false")).strip().lower() in ("1", "true", "yes", "on")

    def server_value(self, key):
        """A value from deepagents.env only (with in-memory overrides)."""
        if key in self.overrides:
            return self.overrides[key] or None
        return self.server.get(key) or None

    @property
    def platform(self):
        value = (self.get("DEPLOY_PLATFORM") or "").strip().lower()
        return PLATFORM_ALIASES.get(value, value)

    @property
    def image(self):
        return f"{self.get('REGISTRY_SERVER')}/{self.get('IMAGE_REPOSITORY')}:{self.get('IMAGE_TAG')}"

    @property
    def postgres_container(self):
        return not self.server_value("POSTGRES_URL")

    @property
    def redis_container(self):
        return not self.server_value("REDIS_URL")

    @property
    def model_provider(self):
        model = self.server_value("DEEPAGENTS_MODEL") or ""
        return model.split(":", 1)[0].lower() if ":" in model else ""

    def configured_agents(self):
        return [a for a in self.catalog if self.server_value(f"{a['prefix']}_MCP_SERVER_URL")]

    def enabled_agents(self):
        explicit = csv(self.server_value("AGENTS_ENABLED"))
        if explicit:
            return explicit
        return [a["id"] for a in self.configured_agents()]


class Report:
    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, message):
        self.errors.append(message)

    def warn(self, message):
        self.warnings.append(message)


def positive_int(cfg, report, key, where):
    value = str(cfg.get(key) or "")
    if not value.isdigit() or int(value) <= 0:
        report.error(f"{key} must be a positive whole number in {where} (got '{value}')")


def validate_server(cfg, report):
    where = os.path.basename(cfg.server_path)

    tag = cfg.get("IMAGE_TAG")
    if not TAG_RE.match(tag or ""):
        report.error(f"IMAGE_TAG '{tag}' is not a valid image tag ({os.path.basename(cfg.platform_path)})")
    elif tag not in cfg.versions.get("image_tags", []):
        report.warn(f"IMAGE_TAG {tag} is not in the list of known releases in versions.json")

    model = cfg.server_value("DEEPAGENTS_MODEL")
    if not model:
        report.error(f"DEEPAGENTS_MODEL is required in {where} (format provider:model, e.g. azure_openai:<deployment>)")
    elif ":" not in model:
        report.error(f"DEEPAGENTS_MODEL '{model}' must have the form provider:model ({where})")
    else:
        provider = cfg.model_provider
        required = PROVIDER_KEYS.get(provider)
        if required is None:
            report.warn(f"Model provider '{provider}' is passed to LangChain as-is; its credentials are not validated")
        for key in required or []:
            if key == "AWS_REGION" and cfg.platform == "kubernetes":
                continue  # EKS IRSA injects the region
            if not cfg.server_value(key):
                report.error(f"{key} is required in {where} for DEEPAGENTS_MODEL={provider}:...")
        if bool(cfg.server_value("AWS_ACCESS_KEY_ID")) != bool(cfg.server_value("AWS_SECRET_ACCESS_KEY")):
            report.error("Set both AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY, or neither to use an IAM role")

    mode = (cfg.server_value("A2A_AUTH_MODE") or "bearer").lower()
    if mode not in ("none", "bearer", "apikey", "oidc", "mtls"):
        report.error(f"A2A_AUTH_MODE must be none, bearer, apikey, oidc or mtls ({where})")
    elif mode == "none":
        report.warn("A2A_AUTH_MODE=none: anyone who can reach the server can call the agents")
    elif mode == "apikey" and not cfg.server_value("A2A_API_KEYS"):
        report.error(f"A2A_API_KEYS is required in {where} when A2A_AUTH_MODE=apikey")
    elif mode == "oidc":
        for key in ("A2A_OIDC_ISSUER", "A2A_OIDC_AUDIENCE", "A2A_OIDC_JWKS_URL"):
            if not cfg.server_value(key):
                report.error(f"{key} is required in {where} when A2A_AUTH_MODE=oidc")

    public = cfg.server_value("PUBLIC_BASE_URL")
    if public and not public.startswith(("http://", "https://")):
        report.error(f"PUBLIC_BASE_URL must start with http:// or https:// ({where})")
    postgres = cfg.server_value("POSTGRES_URL")
    if postgres and not postgres.startswith(("postgresql://", "postgres://")):
        report.error(f"POSTGRES_URL must start with postgresql:// ({where})")
    redis = cfg.server_value("REDIS_URL")
    if redis and not redis.startswith(("redis://", "rediss://")):
        report.error(f"REDIS_URL must start with redis:// or rediss:// ({where})")

    known = {a["id"] for a in cfg.catalog}
    overlay = bool(cfg.server_value("AGENTS_OVERLAY_MANIFEST"))
    enabled = cfg.enabled_agents()
    if not enabled and not overlay:
        report.error(
            f"No agents are configured. In {where}, uncomment the <PREFIX>_MCP_SERVER_URL line of at least one "
            "agent (section 5), or set AGENTS_ENABLED"
        )
    for agent_id in enabled:
        if not AGENT_ID_RE.match(agent_id):
            report.error(f"AGENTS_ENABLED contains an invalid agent id '{agent_id}'")
        elif agent_id not in known and not overlay:
            report.error(f"AGENTS_ENABLED lists unknown agent '{agent_id}'. Known: {', '.join(sorted(known))}")
    by_id = {a["id"]: a for a in cfg.catalog}
    for agent_id in enabled:
        agent = by_id.get(agent_id)
        if agent and not cfg.server_value(f"{agent['prefix']}_MCP_SERVER_URL"):
            report.warn(f"{agent_id} is enabled without {agent['prefix']}_MCP_SERVER_URL: it will start with no tools")
