"""Guided questionnaire (--interactive). Saves answers to deepagents.env / platform.env."""

import getpass
import os
import sys

from . import envfile
from .config import INSTALLER_DIR, PLATFORMS
from .util import InstallerError, plain, section

PROVIDERS = [
    ("azure_openai", "Azure OpenAI", "Deployment name", "my-gpt-deployment",
     [("AZURE_OPENAI_ENDPOINT", "Azure OpenAI endpoint (https://<resource>.openai.azure.com)", False),
      ("AZURE_OPENAI_API_KEY", "Azure OpenAI API key", True),
      ("OPENAI_API_VERSION", "Azure OpenAI API version", False)]),
    ("openai", "OpenAI", "Model", "gpt-5.1", [("OPENAI_API_KEY", "OpenAI API key", True)]),
    ("anthropic", "Anthropic", "Model", "claude-sonnet-4-5", [("ANTHROPIC_API_KEY", "Anthropic API key", True)]),
    ("bedrock_converse", "AWS Bedrock", "Model ID", "us.anthropic.claude-sonnet-4-5-20250929-v1:0",
     [("AWS_REGION", "AWS region", False)]),
    ("google_genai", "Google Gemini", "Model", "gemini-2.5-pro", [("GOOGLE_API_KEY", "Google API key", True)]),
    ("ollama", "Ollama / OpenAI-compatible endpoint (testing)", "Model", "llama3.1:8b",
     [("OPENAI_BASE_URL", "Base URL (e.g. http://host.docker.internal:11434/v1)", False)]),
]
DEFAULT_API_VERSION = "2024-10-21"


def _input(prompt):
    try:
        return input(prompt)
    except EOFError as exc:
        raise InstallerError("Input closed; interactive mode needs a terminal") from exc


def explain(*lines):
    for line in lines:
        plain(f"  {line}")


def ask(question, default=None, secret=False, required=True):
    while True:
        if secret:
            hint = " [press Enter to keep the current value]" if default else ""
            value = getpass.getpass(f"? {question}{hint}: ")
        else:
            hint = f" [{default}]" if default not in (None, "") else ""
            value = _input(f"? {question}{hint}: ").strip()
        value = value or default or ""
        if value or not required:
            return value
        plain("  A value is required.")


def choose(question, options, default=None):
    plain(f"? {question}")
    default_index = 1
    for idx, (value, label) in enumerate(options, 1):
        if value == default:
            default_index = idx
        plain(f"    {idx}) {label}" + (" (default)" if value == default else ""))
    while True:
        raw = _input(f"  Choose 1-{len(options)} [{default_index}]: ").strip()
        if not raw:
            return options[default_index - 1][0]
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return options[int(raw) - 1][0]
        plain("  Please enter one of the listed numbers.")


def confirm(question, default=True):
    suffix = "[Y/n]" if default else "[y/N]"
    while True:
        raw = _input(f"? {question} {suffix}: ").strip().lower()
        if not raw:
            return default
        if raw in ("y", "yes", "n", "no"):
            return raw.startswith("y")


def choose_platform(cfg):
    return choose("Where do you want to deploy the DeepAgents server?", list(PLATFORMS.items()),
                  default=cfg.platform or "compose")


class Answers:
    def __init__(self, cfg):
        self.cfg = cfg
        self.server = {}
        self.platform = {}

    def current(self, key):
        for source in (self.server, self.platform):
            if key in source:
                return source[key]
        return self.cfg.get(key)

    def set_server(self, key, value):
        self.server[key] = value
        self.cfg.set(key, value)

    def set_platform(self, key, value):
        self.platform[key] = value
        self.cfg.set(key, value)


def _platform_step(a):
    section("1. Deployment platform")
    explain("Docker Compose runs the server on this machine. Kubernetes installs the Helm chart",
            "copilot-deepagents-server-oss-stack. ECS and Container Apps deploy into existing cloud infrastructure.")
    a.set_platform("DEPLOY_PLATFORM", choose_platform(a.cfg))
    needs_creds = a.cfg.platform in ("ecs", "aca")
    explain("", f"Images are pulled from {a.current('REGISTRY_SERVER')} with the token from Spotfire Support.")
    a.set_platform("IMAGE_TAG", ask("Image tag", a.current("IMAGE_TAG")))
    user = ask("Registry username" + ("" if needs_creds else " (blank = already logged in)"),
               a.current("REGISTRY_USERNAME"), required=needs_creds)
    a.set_platform("REGISTRY_USERNAME", user)
    if user:
        a.set_platform("REGISTRY_PASSWORD", ask("Registry password / token", a.current("REGISTRY_PASSWORD"), secret=True))


def _model_step(a):
    section("2. Model")
    explain("Every agent uses this model unless deepagents.env sets a per-agent <PREFIX>_DEEPAGENTS_MODEL.")
    current = a.cfg.server_value("DEEPAGENTS_MODEL") or ""
    provider_now = current.split(":", 1)[0] if ":" in current else "azure_openai"
    if provider_now == "openai" and a.cfg.server_value("OPENAI_BASE_URL"):
        provider_now = "ollama"
    provider = choose("Which model provider?", [(p[0], p[1]) for p in PROVIDERS], default=provider_now)
    _, _, label, example, keys = next(p for p in PROVIDERS if p[0] == provider)
    model_now = current.split(":", 1)[1] if ":" in current and provider == provider_now else example
    model = ask(label, model_now)
    a.set_server("DEEPAGENTS_MODEL", f"{'openai' if provider == 'ollama' else provider}:{model}")
    for key, question, secret in keys:
        default = a.cfg.server_value(key) or (DEFAULT_API_VERSION if key == "OPENAI_API_VERSION" else None)
        a.set_server(key, ask(question, default, secret=secret))
    if provider == "ollama":
        a.set_server("OPENAI_API_KEY", a.cfg.server_value("OPENAI_API_KEY") or "ollama")
    if provider == "bedrock_converse" and confirm("Use AWS access keys instead of an IAM role?",
                                                 default=bool(a.cfg.server_value("AWS_ACCESS_KEY_ID"))):
        a.set_server("AWS_ACCESS_KEY_ID", ask("AWS access key ID", a.cfg.server_value("AWS_ACCESS_KEY_ID"), secret=True))
        a.set_server("AWS_SECRET_ACCESS_KEY", ask("AWS secret access key", a.cfg.server_value("AWS_SECRET_ACCESS_KEY"),
                                                  secret=True))


def _storage_step(a):
    section("3. Conversation history (Postgres) and streaming (Redis)")
    explain("Postgres keeps conversation history; Redis coordinates streaming between replicas.",
            "If you have neither, the installer runs them as containers next to the server.")
    if confirm("Do you have an existing PostgreSQL database for DeepAgents?",
               default=bool(a.cfg.server_value("POSTGRES_URL"))):
        a.set_server("POSTGRES_URL", ask("POSTGRES_URL (postgresql://user:password@host:5432/deepagents_checkpoints)",
                                         a.cfg.server_value("POSTGRES_URL"), secret=True))
    else:
        a.set_server("POSTGRES_URL", None)
        if a.cfg.platform == "ecs":
            explain("Without EFS storage, history is lost when the ECS task is replaced.")
            efs = ask("Existing EFS file system ID (blank = no storage)", a.current("ECS_EFS_FILE_SYSTEM_ID"), required=False)
            a.set_platform("ECS_EFS_FILE_SYSTEM_ID", efs)
            if efs:
                a.set_platform("ECS_EFS_ACCESS_POINT_ID", ask("EFS access point ID (uid/gid 999)",
                                                              a.current("ECS_EFS_ACCESS_POINT_ID")))
        elif a.cfg.platform == "aca":
            explain("Without Azure Files storage, history is lost when the app restarts.")
            a.set_platform("ACA_STORAGE_NAME", ask("NFS Azure Files storage name in the environment (blank = no storage)",
                                                   a.current("ACA_STORAGE_NAME"), required=False))
    if confirm("Do you have an existing Redis?", default=bool(a.cfg.server_value("REDIS_URL"))):
        a.set_server("REDIS_URL", ask("REDIS_URL (redis://host:6379/0)", a.cfg.server_value("REDIS_URL"), secret=True))
    else:
        a.set_server("REDIS_URL", None)


def _agents_step(a):
    section("4. Agents")
    explain("All agents are disabled until you give them an MCP server address.",
            "You can also skip this and edit section 5 of deepagents.env later.")
    catalog = a.cfg.catalog
    for idx, agent in enumerate(catalog, 1):
        on = " (enabled)" if a.cfg.server_value(f"{agent['prefix']}_MCP_SERVER_URL") else ""
        plain(f"    {idx:2}) {agent['id']:<26} {agent['label']}{on}")
    current = [str(i) for i, ag in enumerate(catalog, 1) if a.cfg.server_value(f"{ag['prefix']}_MCP_SERVER_URL")]
    raw = ask("Agents to enable (comma-separated numbers, blank = none)", ",".join(current), required=False)
    chosen = {int(x) for x in raw.replace(" ", "").split(",") if x.isdigit() and 1 <= int(x) <= len(catalog)}
    for idx, agent in enumerate(catalog, 1):
        prefix = agent["prefix"]
        if idx not in chosen:
            if a.cfg.server_value(f"{prefix}_MCP_SERVER_URL"):
                a.set_server(f"{prefix}_MCP_SERVER_URL", None)
                a.set_server(f"{prefix}_MCP_BEARER_TOKEN", None)
            continue
        plain(f"  {agent['id']}:")
        a.set_server(f"{prefix}_MCP_SERVER_URL", ask("  MCP server URL", a.cfg.server_value(f"{prefix}_MCP_SERVER_URL")))
        token = ask("  MCP bearer token (blank = none)", a.cfg.server_value(f"{prefix}_MCP_BEARER_TOKEN"),
                    secret=True, required=False)
        a.set_server(f"{prefix}_MCP_BEARER_TOKEN", token or None)


def _ask_platform(a, key, question, required=True):
    a.set_platform(key, ask(question, a.current(key), required=required))


def _platform_settings_step(a):
    section("5. Platform settings")
    explain("Tip: you can also fill these in platform.env with an editor.")
    platform = a.cfg.platform
    if platform == "compose":
        _ask_platform(a, "DEEPAGENTS_HOST_PORT", "Server port on this host")
        _ask_platform(a, "PUBLIC_HOSTNAME", "Host name the Orchestrator uses to reach this machine")
    elif platform == "kubernetes":
        _ask_platform(a, "K8S_CONTEXT", "kubectl context (blank = current)", required=False)
        _ask_platform(a, "K8S_NAMESPACE", "Namespace")
        a.set_platform("K8S_INGRESS_CLASS", choose(
            "How does the Orchestrator reach the server?",
            [("none", "Inside the cluster (no ingress)"), ("nginx", "NGINX ingress"), ("alb", "AWS ALB ingress")],
            default=a.current("K8S_INGRESS_CLASS")))
        if a.current("K8S_INGRESS_CLASS") != "none":
            _ask_platform(a, "K8S_INGRESS_HOST", "Ingress host name")
            _ask_platform(a, "K8S_TLS_SECRET", "TLS Secret (blank = HTTP)", required=False)
    elif platform == "ecs":
        _ask_platform(a, "AWS_PROFILE", "AWS CLI profile (blank = default)", required=False)
        _ask_platform(a, "AWS_REGION", "AWS region")
        _ask_platform(a, "ECS_CLUSTER", "ECS cluster name")
        _ask_platform(a, "ECS_SUBNETS", "Subnet IDs (comma-separated)")
        _ask_platform(a, "ECS_SECURITY_GROUPS", "Security group IDs (comma-separated)")
        explain("The Orchestrator needs a stable address: a Service Connect namespace shared with it,",
                "and/or an existing ALB target group.")
        _ask_platform(a, "ECS_SERVICE_CONNECT_NAMESPACE", "Service Connect namespace (blank = none)", required=False)
        _ask_platform(a, "ECS_TARGET_GROUP_ARN", "ALB target group ARN (blank = none)", required=False)
        if a.current("ECS_TARGET_GROUP_ARN"):
            _ask_platform(a, "DEEPAGENTS_URL", "Load balancer URL", required=False)
        if (a.cfg.server_value("DEEPAGENTS_MODEL") or "").startswith("bedrock") \
                and not a.cfg.server_value("AWS_ACCESS_KEY_ID"):
            _ask_platform(a, "ECS_TASK_ROLE_ARN", "Task role ARN with Bedrock access")
    elif platform == "aca":
        _ask_platform(a, "AZURE_SUBSCRIPTION", "Azure subscription (blank = current)", required=False)
        _ask_platform(a, "AZURE_RESOURCE_GROUP", "Resource group")
        _ask_platform(a, "ACA_ENVIRONMENT", "Container Apps environment")
        a.set_platform("ACA_INGRESS", choose(
            "Ingress", [("internal", "Internal (Orchestrator in the same environment / VNet)"),
                        ("external", "External (public HTTPS)")], default=a.current("ACA_INGRESS")))


def run(cfg):
    if not sys.stdin.isatty():
        raise InstallerError("--interactive needs a terminal")
    section("DeepAgents server guided setup")
    explain("Answers are saved to:", f"  {cfg.server_path}", f"  {cfg.platform_path}",
            "Press Enter to accept the value shown in [brackets].")
    a = Answers(cfg)
    try:
        _platform_step(a)
        _model_step(a)
        _storage_step(a)
        _agents_step(a)
        _platform_settings_step(a)
    finally:
        if a.server or a.platform:
            envfile.update(cfg.server_path, a.server, template=os.path.join(INSTALLER_DIR, "deepagents.env.example"))
            envfile.update(cfg.platform_path, a.platform, template=os.path.join(INSTALLER_DIR, "platform.env.example"))
            plain("")
            explain(f"Saved to {os.path.basename(cfg.server_path)} and {os.path.basename(cfg.platform_path)}.")
    return confirm("Validate and deploy now?")
