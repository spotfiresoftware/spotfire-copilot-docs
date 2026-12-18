"""Guided questionnaire (--interactive). Saves answers to copilot.env / platform.env."""

import getpass
import os
import sys

from . import envfile
from .config import INSTALLER_DIR, LOG_LEVELS, PLATFORMS, PROVIDERS, SSL_MODES
from .render import read_existing_credentials
from .util import InstallerError, plain, section


def _input(prompt):
    try:
        return input(prompt)
    except EOFError as exc:
        raise InstallerError("Input closed; interactive mode needs a terminal") from exc


def explain(*lines):
    for line in lines:
        plain(f"  {line}")


def ask(question, default=None, secret=False, required=True, validate=None):
    while True:
        if secret:
            hint = " [press Enter to keep the current value]" if default else ""
            value = getpass.getpass(f"? {question}{hint}: ")
        else:
            hint = f" [{default}]" if default not in (None, "") else ""
            value = _input(f"? {question}{hint}: ").strip()
        if not value and default not in (None, ""):
            value = default
        if not value and required:
            plain("  A value is required.")
            continue
        if value and validate:
            message = validate(value)
            if message:
                plain(f"  {message}")
                continue
        return value


def choose(question, options, default=None):
    """options: list of (value, label). Returns the chosen value."""
    plain(f"? {question}")
    default_index = 1
    for idx, (value, label) in enumerate(options, 1):
        marker = " (default)" if value == default else ""
        if value == default:
            default_index = idx
        plain(f"    {idx}) {label}{marker}")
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
        if raw in ("y", "yes"):
            return True
        if raw in ("n", "no"):
            return False


def _int_validator(value):
    return None if value.isdigit() and int(value) > 0 else "Enter a positive whole number."


class Answers:
    def __init__(self, cfg):
        self.cfg = cfg
        self.app = {}
        self.platform = {}

    def current(self, key):
        if key in self.app:
            return self.app[key]
        if key in self.platform:
            return self.platform[key]
        return self.cfg.get(key)

    def set_app(self, key, value):
        self.app[key] = value
        self.cfg.set(key, value)

    def set_platform(self, key, value):
        self.platform[key] = value
        self.cfg.set(key, value)


def choose_platform(cfg):
    return choose(
        "Where do you want to deploy Spotfire Copilot?",
        list(PLATFORMS.items()),
        default=cfg.platform or "compose",
    )


def _platform_step(a):
    section("1. Deployment platform")
    explain(
        "Docker Compose runs everything on this machine (a Linux VM or Docker Desktop).",
        "Kubernetes installs the official Helm chart into an existing cluster (AKS, EKS, GKE, ...).",
        "AWS ECS / Fargate and Azure Container Apps deploy into existing cloud infrastructure.",
    )
    a.set_platform("DEPLOY_PLATFORM", choose_platform(a.cfg))


def _release_step(a):
    section("2. Release and registry")
    explain(
        "The Orchestrator and Admin Console run from the same container image.",
        f"Images are pulled from {a.current('REGISTRY_SERVER')} with the pull token Spotfire Support gave you.",
    )
    a.set_app("IMAGE_TAG", ask("Image tag", a.current("IMAGE_TAG")))
    platform = a.cfg.platform
    needs_creds = platform in ("ecs", "aca")
    if not needs_creds:
        explain("Leave the username blank if this machine/cluster is already set up to pull the images.")
    user = ask("Registry username", a.current("REGISTRY_USERNAME"), required=needs_creds)
    a.set_app("REGISTRY_USERNAME", user)
    if user:
        a.set_app("REGISTRY_PASSWORD", ask("Registry password / token", a.current("REGISTRY_PASSWORD"), secret=True))


def _credentials_step(a, out_dir):
    section("3. Credentials")
    explain(
        "The Orchestrator and Admin Console need:",
        "  - SECRET_KEY: signs login tokens and secures Admin Console -> Orchestrator calls (shared by both).",
        "  - Admin password: to sign in to the Admin Console.",
        "  - OAuth2 client ID and secret: Spotfire uses these to call the Orchestrator.",
        "Only bcrypt hashes are deployed; plaintext passwords are never stored in the deployment.",
    )
    existing = read_existing_credentials(out_dir)
    if existing and a.cfg.credentials_source == "generate":
        explain("", "Existing credentials were found in deploy/orchestrator.env and will be reused.")
    options = [
        ("generate", "No - generate them for me (recommended)"),
        ("provided", "Yes - I have the values and will enter them now"),
    ]
    if a.cfg.platform != "compose":
        options.append(("external", "Yes - they are already stored in my platform secret store (reference only)"))
    source = choose(
        "Do you already have Spotfire Copilot credentials from a secret manager or your security team?",
        options,
        default=a.cfg.credentials_source,
    )
    a.set_app("CREDENTIALS_SOURCE", source)
    if source == "provided":
        a.set_app("SECRET_KEY", ask("SECRET_KEY (64 hex characters)", a.current("SECRET_KEY"), secret=True,
                                    validate=lambda v: None if len(v) >= 32 else "Use at least 32 characters."))
        a.set_app("ADMIN_PASSWORD", ask("Admin password", a.current("ADMIN_PASSWORD"), secret=True))
        a.set_app("OAUTH2_CLIENT_ID", ask("OAuth2 client ID", a.current("OAUTH2_CLIENT_ID")))
        a.set_app("OAUTH2_CLIENT_SECRET", ask("OAuth2 client secret", a.current("OAUTH2_CLIENT_SECRET"), secret=True))
    elif source == "external":
        hint = {
            "kubernetes": "Name of the Kubernetes Secret (keys SECRET_KEY, HASHED_ADMIN_PASSWORD, OAUTH2_CLIENT_ID, OAUTH2_CLIENT_SECRET_HASH)",
            "ecs": "ARN of the AWS Secrets Manager secret (JSON with SECRET_KEY, HASHED_ADMIN_PASSWORD, OAUTH2_CLIENT_ID, OAUTH2_CLIENT_SECRET_HASH)",
            "aca": "Azure Key Vault name (secrets secret-key, hashed-admin-password, oauth2-client-id, oauth2-client-secret-hash)",
        }[a.cfg.platform]
        a.set_app("EXTERNAL_CREDENTIALS_REF", ask(hint, a.current("EXTERNAL_CREDENTIALS_REF")))


def _existing_db_prompts(a):
    a.set_app("POSTGRES_CREATE", "false")
    a.set_app("POSTGRES_HOST", ask("PostgreSQL host name or IP", a.current("POSTGRES_HOST")))
    a.set_app("POSTGRES_PORT", ask("Port", a.current("POSTGRES_PORT"), validate=_int_validator))
    a.set_app("POSTGRES_DB", ask("Database name", a.current("POSTGRES_DB")))
    a.set_app("POSTGRES_USER", ask("User name", a.current("POSTGRES_USER")))
    a.set_app("POSTGRES_PASSWORD", ask("Password", a.current("POSTGRES_PASSWORD"), secret=True))
    explain("SSL mode: managed cloud databases usually need 'require'. Use 'disable' only for a server without TLS.")
    a.set_app("POSTGRES_SSLMODE", choose("PostgreSQL SSL mode", [(m, m) for m in SSL_MODES],
                                         default=a.current("POSTGRES_SSLMODE")))


def _postgres_step(a):
    section("4. PostgreSQL database")
    explain(
        "The Orchestrator and Admin Console store users, OAuth clients, conversations and agents in PostgreSQL.",
        "Both services use the same database.",
    )
    can_create = a.cfg.platform in ("compose", "kubernetes")
    if a.cfg.flag("POSTGRES_CREATE"):
        if can_create and confirm("The installer manages a PostgreSQL database for this deployment. Keep using it?"):
            return
    elif a.current("POSTGRES_HOST"):
        explain(f"Configured database: {a.current('POSTGRES_USER')}@{a.current('POSTGRES_HOST')}:"
                f"{a.current('POSTGRES_PORT')}/{a.current('POSTGRES_DB')}")
        if confirm("Use this database?"):
            if not a.current("POSTGRES_PASSWORD"):
                a.set_app("POSTGRES_PASSWORD", ask("Password", None, secret=True))
            return

    for attempt in range(2):
        if confirm("Do you have an existing PostgreSQL database for Spotfire Copilot?", default=False):
            _existing_db_prompts(a)
            return
        if can_create:
            where = "a PostgreSQL container on this host" if a.cfg.platform == "compose" else "PostgreSQL inside the cluster (persistent volume)"
            explain(f"No problem - the installer can create {where} for you.",
                    "A strong password is generated and saved to copilot.env.")
            if confirm("Create a PostgreSQL database for you?"):
                was_creating = a.cfg.flag("POSTGRES_CREATE")
                a.set_app("POSTGRES_CREATE", "true")
                a.set_app("POSTGRES_HOST", "")
                if not was_creating:
                    a.set_app("POSTGRES_PASSWORD", "")
                return
        else:
            explain("AWS ECS and Azure Container Apps need an existing database, for example Amazon RDS for PostgreSQL",
                    "or Azure Database for PostgreSQL - Flexible Server.")
        if attempt == 0:
            explain("A database is required to continue.")
    raise InstallerError("A PostgreSQL database is required. Create one, then run the installer again "
                         "(your other answers have been saved).")


PROVIDER_PROMPTS = {
    "azure_openai": [("AZURE_OPENAI_ENDPOINT", "Azure OpenAI endpoint (https://<resource>.openai.azure.com/)", False),
                     ("AZURE_OPENAI_API_KEY", "Azure OpenAI API key", True),
                     ("AZURE_OPENAI_API_VERSION", "Azure OpenAI API version", False)],
    "openai": [("OPENAI_API_KEY", "OpenAI API key", True)],
    "aws_bedrock": [("AWS_BEDROCK_REGION", "AWS region for Bedrock", False)],
    "vertex_ai": [("VERTEX_PROJECT_ID", "GCP project ID", False),
                  ("VERTEX_LOCATION", "GCP location", False),
                  ("VERTEX_CREDENTIALS_FILE", "Path to the service-account JSON key file on this machine", False)],
    "gemini": [("GEMINI_API_KEY", "Gemini API key", True)],
    "nvidia_nim": [("NVIDIA_BASE_URL", "NVIDIA NIM base URL", False), ("NVIDIA_API_KEY", "NVIDIA API key", True)],
    "ollama": [("OLLAMA_BASE_URL", "Ollama base URL reachable from the containers", False)],
}


def _llm_step(a):
    section("5. LLM provider and model")
    explain(
        "The LLM provider is the service that runs the language model (for example Azure OpenAI or AWS Bedrock).",
        "The model is the specific model or deployment name. An API key authenticates the Orchestrator to the provider.",
    )
    provider = choose("Which LLM provider do you use?", [(k, v["label"]) for k, v in PROVIDERS.items()],
                      default=a.cfg.provider if a.cfg.provider in PROVIDERS else "azure_openai")
    a.set_app("LLM_PROVIDER", provider)
    for key, question, secret in PROVIDER_PROMPTS[provider]:
        a.set_app(key, ask(question, a.current(key), secret=secret))
    if provider == "aws_bedrock":
        explain("Bedrock can use an IAM role (recommended on AWS) or access keys.")
        if confirm("Use AWS access keys instead of an IAM role?", default=bool(a.current("AWS_ACCESS_KEY_ID"))):
            a.set_app("AWS_ACCESS_KEY_ID", ask("AWS access key ID", a.current("AWS_ACCESS_KEY_ID"), secret=True))
            a.set_app("AWS_SECRET_ACCESS_KEY", ask("AWS secret access key", a.current("AWS_SECRET_ACCESS_KEY"), secret=True))
        else:
            a.set_app("AWS_ACCESS_KEY_ID", "")
            a.set_app("AWS_SECRET_ACCESS_KEY", "")
    label = "Deployment name" if provider == "azure_openai" else "Model"
    current_model = a.current("LLM_MODEL") if a.app.get("LLM_PROVIDER") == a.cfg.app.get("LLM_PROVIDER") else None
    a.set_app("LLM_MODEL", ask(f"{label} to use", current_model or PROVIDERS[provider]["default_model"]))


def _services_step(a):
    section("6. Orchestrator and Admin Console")
    explain("The Admin Console is a web UI to manage users, OAuth clients, conversations and agents.")
    a.set_app("ADMIN_CONSOLE_ENABLED", "true" if confirm("Deploy the Admin Console?", a.cfg.admin_enabled) else "false")
    if confirm(f"Keep the default Orchestrator settings (log level {a.current('LOG_LEVEL')}, "
               f"tokens valid {a.current('ACCESS_TOKEN_EXPIRE_DAYS')} days)?"):
        return
    a.set_app("LOG_LEVEL", choose("Log level", [(l, l) for l in LOG_LEVELS], default=a.current("LOG_LEVEL")))
    a.set_app("ACCESS_TOKEN_EXPIRE_DAYS", ask("Access token lifetime in days", a.current("ACCESS_TOKEN_EXPIRE_DAYS"),
                                              validate=_int_validator))


def _ask_platform(a, key, question, required=True, secret=False, validate=None):
    a.set_platform(key, ask(question, a.current(key), required=required, secret=secret, validate=validate))


def _platform_settings_step(a):
    section("7. Platform settings")
    explain("Tip: you can also fill these in platform.env with an editor instead of answering here.")
    platform = a.cfg.platform
    if platform == "compose":
        _ask_platform(a, "PUBLIC_HOSTNAME", "Host name users will use to reach this machine")
        _ask_platform(a, "ORCHESTRATOR_HOST_PORT", "Orchestrator port on this host", validate=_int_validator)
        if a.cfg.admin_enabled:
            _ask_platform(a, "ADMIN_CONSOLE_HOST_PORT", "Admin Console port on this host", validate=_int_validator)
    elif platform == "kubernetes":
        explain("The installer uses your current kubectl context unless K8S_CONTEXT is set.")
        _ask_platform(a, "K8S_CONTEXT", "kubectl context (blank = current context)", required=False)
        _ask_platform(a, "K8S_NAMESPACE", "Namespace")
        a.set_platform("K8S_INGRESS_CLASS", choose(
            "How should users reach the services?",
            [("none", "No ingress - use kubectl port-forward or my own routing"),
             ("nginx", "NGINX ingress controller"),
             ("alb", "AWS Load Balancer Controller (ALB)")],
            default=a.current("K8S_INGRESS_CLASS")))
        if a.current("K8S_INGRESS_CLASS") != "none":
            _ask_platform(a, "K8S_ORCHESTRATOR_HOST", "Orchestrator host name")
            if a.cfg.admin_enabled:
                _ask_platform(a, "K8S_ADMIN_CONSOLE_HOST", "Admin Console host name")
            _ask_platform(a, "K8S_ORCHESTRATOR_TLS_SECRET", "TLS Secret for the Orchestrator host (blank = HTTP)", required=False)
            if a.cfg.admin_enabled:
                _ask_platform(a, "K8S_ADMIN_CONSOLE_TLS_SECRET", "TLS Secret for the Admin Console host (blank = HTTP)", required=False)
    elif platform == "ecs":
        explain("The ECS cluster, subnets and security groups must already exist.")
        _ask_platform(a, "AWS_PROFILE", "AWS CLI profile (blank = default credentials)", required=False)
        _ask_platform(a, "AWS_REGION", "AWS region")
        _ask_platform(a, "ECS_CLUSTER", "ECS cluster name")
        _ask_platform(a, "ECS_SUBNETS", "Subnet IDs (comma-separated)")
        _ask_platform(a, "ECS_SECURITY_GROUPS", "Security group IDs (comma-separated)")
        if a.cfg.admin_enabled:
            explain("The Admin Console reaches the Orchestrator through ECS Service Connect (Cloud Map namespace).")
            _ask_platform(a, "ECS_SERVICE_CONNECT_NAMESPACE", "Cloud Map namespace name or ARN")
        if a.cfg.provider == "aws_bedrock" and not a.current("AWS_ACCESS_KEY_ID"):
            _ask_platform(a, "ECS_TASK_ROLE_ARN", "Task role ARN with Bedrock access")
        _ask_platform(a, "ECS_ORCHESTRATOR_TARGET_GROUP_ARN", "ALB target group ARN for the Orchestrator (optional)", required=False)
        _ask_platform(a, "ORCHESTRATOR_PUBLIC_URL", "Public Orchestrator URL, e.g. the ALB address (optional)", required=False)
        if a.cfg.admin_enabled:
            _ask_platform(a, "ECS_ADMIN_CONSOLE_TARGET_GROUP_ARN", "ALB target group ARN for the Admin Console (optional)", required=False)
            _ask_platform(a, "ADMIN_CONSOLE_PUBLIC_URL", "Public Admin Console URL (optional)", required=False)
    elif platform == "aca":
        explain("The resource group and Container Apps environment must already exist.")
        _ask_platform(a, "AZURE_SUBSCRIPTION", "Azure subscription (blank = current az account)", required=False)
        _ask_platform(a, "AZURE_RESOURCE_GROUP", "Resource group")
        _ask_platform(a, "ACA_ENVIRONMENT", "Container Apps environment name")
        a.set_platform("ACA_INGRESS", choose("Ingress", [("external", "External (internet-facing)"),
                                                         ("internal", "Internal (VNet only)")],
                                             default=a.current("ACA_INGRESS")))
        if confirm("Store secrets in Azure Key Vault (instead of Container App secrets)?",
                   default=bool(a.current("ACA_KEYVAULT_NAME"))):
            _ask_platform(a, "ACA_KEYVAULT_NAME", "Key Vault name")
            _ask_platform(a, "ACA_IDENTITY_RESOURCE_ID", "User-assigned identity resource ID")
        else:
            a.set_platform("ACA_KEYVAULT_NAME", "")


def run(cfg, out_dir):
    if not sys.stdin.isatty():
        raise InstallerError("--interactive needs a terminal")
    section("Spotfire Copilot guided setup")
    explain(
        "This questionnaire walks you through the settings and saves them to:",
        f"  {cfg.app_path}",
        f"  {cfg.platform_path}",
        "Press Enter to accept the value shown in [brackets].",
    )
    a = Answers(cfg)
    saved = False
    try:
        _platform_step(a)
        _release_step(a)
        _credentials_step(a, out_dir)
        _postgres_step(a)
        _llm_step(a)
        _services_step(a)
        _platform_settings_step(a)
    finally:
        if a.app or a.platform:
            envfile.update(cfg.app_path, a.app, template=os.path.join(INSTALLER_DIR, "copilot.env.example"))
            envfile.update(cfg.platform_path, a.platform, template=os.path.join(INSTALLER_DIR, "platform.env.example"))
            saved = True
    if saved:
        section("Saved")
        explain(f"Your answers were saved to {os.path.basename(cfg.app_path)} and {os.path.basename(cfg.platform_path)}.")
    return confirm("Validate and deploy now?")
