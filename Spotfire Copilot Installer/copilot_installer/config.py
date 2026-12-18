"""Customer-facing settings, defaults, LLM provider translation and validation."""

import json
import os
import re

from . import envfile

INSTALLER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PLATFORMS = {
    "compose": "Docker Compose (single host)",
    "kubernetes": "Kubernetes (Helm chart orchestrator-stack)",
    "ecs": "AWS ECS / Fargate",
    "aca": "Azure Container Apps",
}
PLATFORM_ALIASES = {
    "docker-compose": "compose",
    "docker": "compose",
    "k8s": "kubernetes",
    "helm": "kubernetes",
    "aws-ecs": "ecs",
    "fargate": "ecs",
    "azure-aca": "aca",
    "azure": "aca",
    "containerapps": "aca",
}

CATEGORIES = ("FAST", "LARGE", "VISION", "CODE", "REASONING")

# Plugin entry points, env prefixes and default temperatures match the
# values the legacy deployment scripts wrote for each provider.
PROVIDERS = {
    "azure_openai": {
        "label": "Azure OpenAI",
        "plugin": "plugins.models.azure_openai_enhanced:AzureOpenAIPlugin",
        "prefix": "AZURE",
        "temps": (0.3, 0.2, 0.1, 0.0, 0.2),
        "default_model": "gpt-4o",
        "required": ["AZURE_OPENAI_API_KEY", "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_VERSION"],
    },
    "openai": {
        "label": "OpenAI",
        "plugin": "plugins.models.openai_enhanced:OpenAIPlugin",
        "prefix": "OPENAI",
        "temps": (0.3, 0.2, 0.1, 0.0, 0.2),
        "default_model": "gpt-4o",
        "required": ["OPENAI_API_KEY"],
    },
    "aws_bedrock": {
        "label": "AWS Bedrock",
        "plugin": "plugins.models.bedrock_enhanced:BedrockPlugin",
        "prefix": "BEDROCK",
        "temps": (0.3, 0.2, 0.1, 0.0, 1.0),
        "default_model": "anthropic.claude-3-5-sonnet-20241022-v2:0",
        "required": ["AWS_BEDROCK_REGION"],
    },
    "vertex_ai": {
        "label": "Google Vertex AI",
        "plugin": "plugins.models.vertexai_enhanced:VertexAIPlugin",
        "prefix": "VERTEXAI",
        "temps": (0.3, 0.2, 0.1, 0.0, 0.1),
        "default_model": "gemini-2.0-flash",
        "required": ["VERTEX_PROJECT_ID", "VERTEX_LOCATION", "VERTEX_CREDENTIALS_FILE"],
    },
    "gemini": {
        "label": "Google Gemini API",
        "plugin": "plugins.models.gemini_enhanced:GeminiPlugin",
        "prefix": "GEMINI",
        "temps": (0.3, 0.2, 0.1, 0.0, 0.1),
        "default_model": "gemini-2.0-flash",
        "required": ["GEMINI_API_KEY"],
    },
    "nvidia_nim": {
        "label": "NVIDIA NIM",
        "plugin": "plugins.models.nvidia_nim_enhanced:NvidiaNimPlugin",
        "prefix": "NVIDIA",
        "temps": (0.3, 0.2, 0.1, 0.0, 0.2),
        "default_model": "meta/llama-3.1-70b-instruct",
        "required": ["NVIDIA_API_KEY", "NVIDIA_BASE_URL"],
    },
    "ollama": {
        "label": "Ollama (testing only)",
        "plugin": "plugins.models.ollama_enhanced:OllamaPlugin",
        "prefix": "OLLAMA",
        "temps": (0.3, 0.2, 0.1, 0.0, 0.2),
        "default_model": "llama3.1:8b",
        "required": ["OLLAMA_BASE_URL"],
    },
}

VERTEX_CREDENTIALS_MOUNT = "/app/credentials/credentials.json"

# The Orchestrator loads an embeddings and a retriever plugin at startup even without RAG.
# Both are lazy: nothing connects until a RAG request is made.
EMBEDDINGS_PLUGINS = {
    "azure_openai": "plugins.embeddings.az_openai:AzOpenAIEmbeddingsPlugin",
    "openai": "plugins.embeddings.openai:OpenAIEmbeddingsPlugin",
    "aws_bedrock": "plugins.embeddings.bedrock:BedrockEmbeddingsPlugin",
    "vertex_ai": "plugins.embeddings.vertexai:VertexAIEmbeddingsPlugin",
    "gemini": "plugins.embeddings.vertexai:VertexAIEmbeddingsPlugin",
    "nvidia_nim": "plugins.embeddings.nvidia_nim:NvidiaNimEmbeddingsPlugin",
    "ollama": "plugins.embeddings.ollama:OllamaEmbeddingsPlugin",
}
PLACEHOLDER_RETRIEVER = "plugins.retrievers.milvus:MilvusRetrieverPlugin"

DEFAULTS = {
    "IMAGE_TAG": None,  # filled from versions.json
    "REGISTRY_SERVER": "copilotoci.azurecr.io",
    "IMAGE_REPOSITORY": "spotfirecopilot/llm-orchestrator",
    "CREDENTIALS_SOURCE": "generate",
    "POSTGRES_PORT": "5432",
    "POSTGRES_DB": "orchestrator",
    "POSTGRES_USER": "orchestrator",
    "POSTGRES_SSLMODE": "require",
    "POSTGRES_CREATE": "false",
    "LLM_PROVIDER": "azure_openai",
    "AZURE_OPENAI_API_VERSION": "2024-02-15-preview",
    "AWS_BEDROCK_REGION": "us-east-1",
    "VERTEX_LOCATION": "us-central1",
    "NVIDIA_BASE_URL": "https://integrate.api.nvidia.com/v1",
    "OLLAMA_BASE_URL": "http://host.docker.internal:11434",
    "LOG_LEVEL": "INFO",
    "ACCESS_TOKEN_EXPIRE_DAYS": "30",
    "ADMIN_CONSOLE_ENABLED": "true",
    # platform.env
    "COMPOSE_PROJECT_NAME": "spotfire-copilot",
    "ORCHESTRATOR_HOST_PORT": "8080",
    "ADMIN_CONSOLE_HOST_PORT": "8081",
    "POSTGRES_HOST_PORT": "5432",
    "PUBLIC_HOSTNAME": "localhost",
    "K8S_NAMESPACE": "spotfire-copilot",
    "K8S_RELEASE_NAME": "orchestrator",
    "K8S_CHART": "oci://copilotoci.azurecr.io/spotfirecopilot/orchestrator-stack",
    "K8S_CHART_VERSION": None,  # filled from versions.json
    "K8S_IMAGE_PULL_SECRET": "orchestrator-acr-pull",
    "K8S_ORCHESTRATOR_REPLICAS": "2",
    "K8S_ADMIN_CONSOLE_REPLICAS": "1",
    "K8S_INGRESS_CLASS": "none",
    "K8S_POSTGRES_SIZE": "20Gi",
    "ECS_SERVICE_PREFIX": "spotfire-copilot",
    "ECS_ASSIGN_PUBLIC_IP": "DISABLED",
    "ECS_TASK_CPU": "1024",
    "ECS_TASK_MEMORY": "2048",
    "ECS_DESIRED_COUNT": "1",
    "ECS_SECRETS_PREFIX": "spotfire-copilot",
    "ACA_APP_PREFIX": "spotfire-copilot",
    "ACA_INGRESS": "external",
    "ACA_CPU": "1.0",
    "ACA_MEMORY": "2Gi",
    "ACA_MIN_REPLICAS": "1",
    "ACA_MAX_REPLICAS": "3",
}

SSL_MODES = ("disable", "allow", "prefer", "require", "verify-ca", "verify-full")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
TRUE_VALUES = ("1", "true", "yes", "y", "on")
PG_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
TAG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")


def load_versions():
    with open(os.path.join(INSTALLER_DIR, "versions.json"), "r", encoding="utf-8") as handle:
        return json.load(handle)


class Config:
    """Merged view of copilot.env and platform.env with defaults."""

    def __init__(self, app_path, platform_path):
        self.app_path = app_path
        self.platform_path = platform_path
        self.versions = load_versions()
        self.app = envfile.load_optional(app_path)
        self.platform_values = envfile.load_optional(platform_path)
        self.overrides = {}
        self.allow_unlisted = False

    def get(self, key, default=None):
        sources = (self.overrides,) if key in self.overrides else (self.app, self.platform_values)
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

    def flag(self, key):
        return str(self.get(key, "false")).strip().lower() in TRUE_VALUES

    def set(self, key, value):
        self.overrides[key] = value

    @property
    def platform(self):
        value = (self.get("DEPLOY_PLATFORM") or "").strip().lower()
        return PLATFORM_ALIASES.get(value, value)

    @property
    def provider(self):
        return (self.get("LLM_PROVIDER") or "").strip().lower()

    @property
    def image(self):
        return f"{self.get('REGISTRY_SERVER')}/{self.get('IMAGE_REPOSITORY')}:{self.get('IMAGE_TAG')}"

    @property
    def admin_enabled(self):
        return self.flag("ADMIN_CONSOLE_ENABLED")

    @property
    def credentials_source(self):
        return (self.get("CREDENTIALS_SOURCE") or "generate").strip().lower()


def normalize_sslmode(value):
    value = (value or "").strip().lower()
    if value in ("", "disabled", "false", "off", "none", "no"):
        return "disable"
    if value in ("true", "on", "yes", "enable", "enabled", "ssl"):
        return "require"
    return value


def gpt5_compatible(model):
    model = (model or "").lower()
    return model.startswith(("gpt-5", "gpt5")) or bool(re.match(r"^o[134](-|$)", model))


def provider_env(cfg):
    """Translate customer LLM settings into (config, secrets) the Orchestrator expects."""
    name = cfg.provider
    spec = PROVIDERS[name]
    model = cfg.get("LLM_MODEL") or spec["default_model"]
    config, secrets = {}, {}
    config["MODEL_PLUGIN_ENTRY_POINT"] = spec["plugin"]
    config["SECONDARY_MODEL_PLUGIN_ENTRY_POINT"] = spec["plugin"]
    config["EMBEDDINGS_PLUGIN_ENTRY_POINT"] = EMBEDDINGS_PLUGINS[name]
    config["RETRIEVER_PLUGIN_ENTRY_POINT"] = PLACEHOLDER_RETRIEVER

    if name == "azure_openai":
        config["OPENAI_API_TYPE"] = "azure"
        config["AZURE_OPENAI_ENDPOINT"] = cfg.get("AZURE_OPENAI_ENDPOINT")
        config["OPENAI_API_VERSION"] = cfg.get("AZURE_OPENAI_API_VERSION")
        secrets["OPENAI_API_KEY"] = cfg.get("AZURE_OPENAI_API_KEY")
    elif name == "openai":
        config["OPENAI_API_TYPE"] = "openai"
        if cfg.get("OPENAI_API_BASE"):
            config["OPENAI_API_BASE"] = cfg.get("OPENAI_API_BASE")
        secrets["OPENAI_API_KEY"] = cfg.get("OPENAI_API_KEY")
    elif name == "aws_bedrock":
        config["AWS_REGION"] = cfg.get("AWS_BEDROCK_REGION")
        for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
            if cfg.get(key):
                secrets[key] = cfg.get(key)
    elif name == "vertex_ai":
        config["PROJECT_ID"] = cfg.get("VERTEX_PROJECT_ID")
        config["LOCATION_ID"] = cfg.get("VERTEX_LOCATION")
        config["GOOGLE_APPLICATION_CREDENTIALS"] = VERTEX_CREDENTIALS_MOUNT
    elif name == "gemini":
        secrets["GOOGLE_API_KEY"] = cfg.get("GEMINI_API_KEY")
    elif name == "nvidia_nim":
        config["NVIDIA_BASE_URL"] = cfg.get("NVIDIA_BASE_URL")
        secrets["NVIDIA_API_KEY"] = cfg.get("NVIDIA_API_KEY")
    elif name == "ollama":
        config["OLLAMA_BASE_URL"] = cfg.get("OLLAMA_BASE_URL")

    config["MODEL_NAME"] = model
    if name in ("azure_openai", "openai") and gpt5_compatible(model):
        config["OPENAI_GPT5_COMPATIBLE"] = "true"

    # The Orchestrator only applies a category override when BOTH model and temperature are set.
    for category, default_temp in zip(CATEGORIES, spec["temps"]):
        override = cfg.get(f"LLM_{category}_MODEL")
        if override:
            config[f"{spec['prefix']}_{category}_MODEL"] = override
            config[f"{spec['prefix']}_{category}_TEMPERATURE"] = cfg.get(f"LLM_{category}_TEMPERATURE") or str(default_temp)
    return config, secrets


def database_urls(cfg, host):
    from urllib.parse import quote

    user = quote(cfg.get("POSTGRES_USER"), safe="")
    password = quote(cfg.get("POSTGRES_PASSWORD") or "", safe="")
    port = cfg.get("POSTGRES_PORT")
    db = cfg.get("POSTGRES_DB")
    sslmode = normalize_sslmode(cfg.get("POSTGRES_SSLMODE"))
    async_url = f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{db}"
    sync_url = f"postgresql://{user}:{password}@{host}:{port}/{db}"
    # asyncpg takes ssl=<mode>, psycopg2 takes sslmode=<mode>; "disable" must be omitted entirely.
    if sslmode != "disable":
        async_url += f"?ssl={sslmode}"
        sync_url += f"?sslmode={sslmode}"
    return async_url, sync_url, sslmode


class Report:
    """Collects validation errors and warnings so they are all shown at once."""

    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, message):
        self.errors.append(message)

    def warn(self, message):
        self.warnings.append(message)

    def require(self, cfg, key, where, why=""):
        if not cfg.get(key):
            self.error(f"{key} is required in {where}" + (f" ({why})" if why else ""))
            return False
        return True


def positive_int(cfg, report, key, where):
    value = str(cfg.get(key) or "")
    if not value.isdigit() or int(value) <= 0:
        report.error(f"{key} must be a positive whole number in {where} (got '{value}')")


def validate_app(cfg, report):
    app = os.path.basename(cfg.app_path)

    tag = cfg.get("IMAGE_TAG")
    if not TAG_RE.match(tag or ""):
        report.error(f"IMAGE_TAG '{tag}' is not a valid image tag ({app})")
    elif tag not in cfg.versions.get("image_tags", []):
        report.warn(f"IMAGE_TAG {tag} is not in the list of known releases in versions.json")

    source = cfg.credentials_source
    if source not in ("generate", "provided", "external"):
        report.error(f"CREDENTIALS_SOURCE must be generate, provided or external ({app})")
    elif source == "provided":
        report.require(cfg, "SECRET_KEY", app, "CREDENTIALS_SOURCE=provided")
        report.require(cfg, "OAUTH2_CLIENT_ID", app, "CREDENTIALS_SOURCE=provided")
        if not (cfg.get("ADMIN_PASSWORD") or cfg.get("HASHED_ADMIN_PASSWORD")):
            report.error(f"ADMIN_PASSWORD or HASHED_ADMIN_PASSWORD is required in {app} (CREDENTIALS_SOURCE=provided)")
        if not (cfg.get("OAUTH2_CLIENT_SECRET") or cfg.get("OAUTH2_CLIENT_SECRET_HASH")):
            report.error(f"OAUTH2_CLIENT_SECRET or OAUTH2_CLIENT_SECRET_HASH is required in {app} (CREDENTIALS_SOURCE=provided)")
        secret_key = cfg.get("SECRET_KEY") or ""
        if secret_key and len(secret_key) < 32:
            report.error("SECRET_KEY must be at least 32 characters (64 hex characters recommended)")
        for key in ("HASHED_ADMIN_PASSWORD", "OAUTH2_CLIENT_SECRET_HASH"):
            value = cfg.get(key)
            if value and not value.startswith(("$2a$", "$2b$", "$2y$")):
                report.error(f"{key} must be a bcrypt hash starting with $2b$ ({app})")
    elif source == "external":
        report.require(cfg, "EXTERNAL_CREDENTIALS_REF", app, "CREDENTIALS_SOURCE=external")

    creating = cfg.flag("POSTGRES_CREATE")
    if not creating:
        if not cfg.get("POSTGRES_HOST"):
            report.error(
                f"POSTGRES_HOST is required in {app}. If you do not have a PostgreSQL database, "
                "set POSTGRES_CREATE=true (Docker Compose / Kubernetes) or run with --interactive"
            )
        report.require(cfg, "POSTGRES_PASSWORD", app, "existing PostgreSQL")
    for key in ("POSTGRES_DB", "POSTGRES_USER"):
        if not PG_IDENT_RE.match(cfg.get(key) or ""):
            report.error(f"{key} must start with a letter or underscore and contain only letters, digits and underscores ({app})")
    port = str(cfg.get("POSTGRES_PORT"))
    if not port.isdigit() or not 0 < int(port) < 65536:
        report.error(f"POSTGRES_PORT must be a port number ({app})")
    if normalize_sslmode(cfg.get("POSTGRES_SSLMODE")) not in SSL_MODES:
        report.error(f"POSTGRES_SSLMODE must be one of: {', '.join(SSL_MODES)} ({app})")

    provider = cfg.provider
    if provider not in PROVIDERS:
        report.error(f"LLM_PROVIDER must be one of: {', '.join(PROVIDERS)} ({app})")
    else:
        for key in PROVIDERS[provider]["required"]:
            report.require(cfg, key, app, f"LLM_PROVIDER={provider}")
        if provider == "vertex_ai" and cfg.get("VERTEX_CREDENTIALS_FILE"):
            if not os.path.isfile(os.path.expanduser(cfg.get("VERTEX_CREDENTIALS_FILE"))):
                report.error(f"VERTEX_CREDENTIALS_FILE not found: {cfg.get('VERTEX_CREDENTIALS_FILE')}")
        if provider == "ollama":
            report.warn("LLM_PROVIDER=ollama is intended for testing only")
        if provider == "aws_bedrock" and bool(cfg.get("AWS_ACCESS_KEY_ID")) != bool(cfg.get("AWS_SECRET_ACCESS_KEY")):
            report.error("Set both AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY, or neither to use an IAM role")
        for category in CATEGORIES:
            temp = cfg.get(f"LLM_{category}_TEMPERATURE")
            if temp:
                try:
                    float(temp)
                except ValueError:
                    report.error(f"LLM_{category}_TEMPERATURE must be a number ({app})")

    if (cfg.get("LOG_LEVEL") or "").upper() not in LOG_LEVELS:
        report.error(f"LOG_LEVEL must be one of: {', '.join(LOG_LEVELS)} ({app})")
    positive_int(cfg, report, "ACCESS_TOKEN_EXPIRE_DAYS", app)
    if cfg.get("AGENT_REGISTRY_ENABLED") and cfg.flag("AGENT_REGISTRY_ENABLED"):
        report.warn("Ecosystem agents are not deployed by this installer version; AGENT_REGISTRY_* settings are ignored")
