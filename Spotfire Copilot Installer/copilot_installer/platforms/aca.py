"""Azure Container Apps deployment (existing resource group and Container Apps environment)."""

import json
import os
import time

from .. import registry
from ..health import FAIL, PASS, SKIP, Check, admin_login_check, http_check, oauth_check, tcp_reachable
from ..util import info, ok, run, secret_tempfile, write_private
from . import Platform

CRED_KEYS = ("SECRET_KEY", "HASHED_ADMIN_PASSWORD", "OAUTH2_CLIENT_ID", "OAUTH2_CLIENT_SECRET_HASH")


def _secret_name(env_key):
    return env_key.lower().replace("_", "-")


class AcaPlatform(Platform):
    key = "aca"
    label = "Azure Container Apps"
    tools = (("az", "Install the Azure CLI and run 'az login'."),)

    def __init__(self):
        self.env_id = None
        self.location = None
        self.vault_uri = None

    # --- helpers ------------------------------------------------------------
    def _az(self, cfg, *args):
        cmd = ["az", *args, "--only-show-errors", "-o", "json"]
        if cfg.get("AZURE_SUBSCRIPTION") and args[0] not in ("extension",):
            cmd += ["--subscription", cfg.get("AZURE_SUBSCRIPTION")]
        return cmd

    def _json(self, cfg, *args, check=True, log_output=True):
        result = run(self._az(cfg, *args), check=check, log_output=log_output, timeout=600)
        if result.returncode != 0:
            return None
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def _app(self, cfg, component):
        return f"{cfg.get('ACA_APP_PREFIX')}-{component}"

    def _rg(self, cfg):
        return cfg.get("AZURE_RESOURCE_GROUP")

    # --- validation ---------------------------------------------------------
    def validate(self, cfg, report):
        where = os.path.basename(cfg.platform_path)
        app = os.path.basename(cfg.app_path)
        for key in ("AZURE_RESOURCE_GROUP", "ACA_ENVIRONMENT", "ACA_APP_PREFIX"):
            report.require(cfg, key, where)
        for key in ("REGISTRY_USERNAME", "REGISTRY_PASSWORD"):
            report.require(cfg, key, app, "Container Apps pull the images with these credentials")
        from ..config import positive_int

        for key in ("ACA_MIN_REPLICAS", "ACA_MAX_REPLICAS"):
            positive_int(cfg, report, key, where)
        if (cfg.get("ACA_INGRESS") or "").lower() not in ("external", "internal"):
            report.error(f"ACA_INGRESS must be external or internal ({where})")
        if (cfg.get("ACA_KEYVAULT_NAME") or cfg.credentials_source == "external") and not cfg.get("ACA_IDENTITY_RESOURCE_ID"):
            report.error(f"ACA_IDENTITY_RESOURCE_ID is required in {where} to read secrets from Azure Key Vault")
        if cfg.provider == "vertex_ai":
            report.error("LLM_PROVIDER=vertex_ai needs a service-account key file and is not supported on Azure Container Apps "
                         "by this installer; use gemini, or deploy with Docker Compose / Kubernetes")

    def preflight(self, cfg, report, ctx):
        account = self._json(cfg, "account", "show", check=False)
        if not account:
            report.error("Azure CLI is not signed in (run 'az login'" +
                         (f" and check AZURE_SUBSCRIPTION={cfg.get('AZURE_SUBSCRIPTION')}" if cfg.get("AZURE_SUBSCRIPTION") else "") + ")")
            return
        ok(f"Azure subscription {account.get('name')} ({account.get('id')})")
        if run(["az", "extension", "show", "--name", "containerapp", "--only-show-errors"], check=False).returncode != 0:
            report.error("The Azure CLI 'containerapp' extension is missing. Install it with: az extension add --name containerapp")
            return
        if self._json(cfg, "group", "show", "--name", self._rg(cfg), check=False) is None:
            report.error(f"Resource group '{self._rg(cfg)}' not found")
            return
        env = self._json(cfg, "containerapp", "env", "show", "--name", cfg.get("ACA_ENVIRONMENT"),
                         "--resource-group", self._rg(cfg), check=False)
        if env is None:
            report.error(f"Container Apps environment '{cfg.get('ACA_ENVIRONMENT')}' not found in {self._rg(cfg)}")
        else:
            self.env_id, self.location = env["id"], env["location"]
            ok(f"Container Apps environment {cfg.get('ACA_ENVIRONMENT')} ({self.location})")

        vault = cfg.get("ACA_KEYVAULT_NAME") or (cfg.get("EXTERNAL_CREDENTIALS_REF") if cfg.credentials_source == "external" else None)
        if vault:
            kv = self._json(cfg, "keyvault", "show", "--name", vault, check=False)
            if kv is None:
                report.error(f"Key Vault '{vault}' not found or not accessible")
            else:
                self.vault_uri = kv["properties"]["vaultUri"]
                ok(f"Key Vault {vault} available")

        if registry.check_image(cfg, report):
            ok(f"Image available: {cfg.image}")

        if not ctx.options.skip_db_check:
            reachable, detail = tcp_reachable(cfg.get("POSTGRES_HOST"), cfg.get("POSTGRES_PORT"))
            if reachable:
                ok("PostgreSQL port reachable from this machine")
            else:
                report.warn(f"PostgreSQL {cfg.get('POSTGRES_HOST')}:{cfg.get('POSTGRES_PORT')} is not reachable from this "
                            f"machine ({detail}). Expected for private databases; the Container Apps must be able to reach it.")

    # --- rendering ----------------------------------------------------------
    def orchestrator_internal_url(self, cfg):
        return f"http://{self._app(cfg, 'orchestrator')}"

    def fetch_existing_credentials(self, cfg):
        secrets = self._json(cfg, "containerapp", "secret", "list", "--name", self._app(cfg, "orchestrator"),
                             "--resource-group", self._rg(cfg), "--show-values", check=False, log_output=False)
        if not secrets:
            return {}
        by_name = {s.get("name"): s.get("value") for s in secrets}
        return {k: by_name[_secret_name(k)] for k in CRED_KEYS if by_name.get(_secret_name(k))}

    def plan(self, cfg):
        apps = [self._app(cfg, "orchestrator")] + ([self._app(cfg, "admin-console")] if cfg.admin_enabled else [])
        store = f"Key Vault {cfg.get('ACA_KEYVAULT_NAME')}" if cfg.get("ACA_KEYVAULT_NAME") else "Container App secrets"
        return [f"Container Apps {', '.join(apps)} in {self._rg(cfg)} / {cfg.get('ACA_ENVIRONMENT')}",
                f"Secrets stored in {store}"]

    # --- deployment ---------------------------------------------------------
    def _secret_entries(self, cfg, app_name, secrets, external_keys):
        entries = []
        identity = cfg.get("ACA_IDENTITY_RESOURCE_ID")
        vault = cfg.get("ACA_KEYVAULT_NAME")
        for key, value in secrets.items():
            name = _secret_name(key)
            if vault:
                kv_name = f"{app_name}-{name}"
                with secret_tempfile(str(value)) as path:
                    run(self._az(cfg, "keyvault", "secret", "set", "--vault-name", vault, "--name", kv_name,
                                 "--file", path, "--encoding", "utf-8"), log_output=False)
                entries.append({"name": name, "keyVaultUrl": f"{self.vault_uri}secrets/{kv_name}", "identity": identity})
            else:
                entries.append({"name": name, "value": str(value)})
        for key in external_keys:
            entries.append({"name": _secret_name(key), "keyVaultUrl": f"{self.vault_uri}secrets/{_secret_name(key)}",
                            "identity": identity})
        return entries

    def _spec(self, cfg, component, port, health_path, env, secret_entries, checksum, command=None):
        container = {
            "name": component,
            "image": cfg.image,
            "env": [{"name": k, "value": str(v)} for k, v in env.items()]
                   + [{"name": "COPILOT_CONFIG_CHECKSUM", "value": checksum}]
                   + [{"name": e["name"].upper().replace("-", "_"), "secretRef": e["name"]}
                      for e in secret_entries if e["name"] != "registry-password"],
            "resources": {"cpu": float(cfg.get("ACA_CPU")), "memory": cfg.get("ACA_MEMORY")},
            "probes": [
                {"type": "Startup", "httpGet": {"path": health_path, "port": port}, "periodSeconds": 10,
                 "failureThreshold": 30, "timeoutSeconds": 5},
                {"type": "Liveness", "httpGet": {"path": health_path, "port": port}, "periodSeconds": 30,
                 "failureThreshold": 3, "timeoutSeconds": 10},
                {"type": "Readiness", "httpGet": {"path": health_path, "port": port}, "periodSeconds": 10,
                 "failureThreshold": 3, "timeoutSeconds": 5},
            ],
        }
        if command:
            container["command"] = command
        spec = {
            "location": self.location,
            "properties": {
                "managedEnvironmentId": self.env_id,
                "configuration": {
                    "activeRevisionsMode": "Single",
                    "ingress": {"external": cfg.get("ACA_INGRESS").lower() == "external", "targetPort": port,
                                "transport": "auto", "allowInsecure": False},
                    "secrets": secret_entries,
                    "registries": [{"server": cfg.get("REGISTRY_SERVER"), "username": cfg.get("REGISTRY_USERNAME"),
                                    "passwordSecretRef": "registry-password"}],
                },
                "template": {
                    "containers": [container],
                    "scale": {"minReplicas": int(cfg.get("ACA_MIN_REPLICAS")), "maxReplicas": int(cfg.get("ACA_MAX_REPLICAS"))},
                },
            },
        }
        if cfg.get("ACA_IDENTITY_RESOURCE_ID"):
            spec["identity"] = {"type": "UserAssigned", "userAssignedIdentities": {cfg.get("ACA_IDENTITY_RESOURCE_ID"): {}}}
        return spec

    def _apply(self, cfg, ctx, component, spec):
        name = self._app(cfg, component)
        redacted = json.loads(json.dumps(spec))
        for entry in redacted["properties"]["configuration"]["secrets"]:
            if "value" in entry:
                entry["value"] = "****"
        write_private(os.path.join(ctx.out_dir, f"aca-{component}.json"), json.dumps(redacted, indent=2) + "\n")
        exists = self._json(cfg, "containerapp", "show", "--name", name, "--resource-group", self._rg(cfg),
                            check=False, log_output=False) is not None
        info(f"{'Updating' if exists else 'Creating'} Container App {name} ...")
        with secret_tempfile(json.dumps(spec), ".yaml") as path:
            run(self._az(cfg, "containerapp", "update" if exists else "create", "--name", name,
                         "--resource-group", self._rg(cfg), "--yaml", path), log_output=False)
        ok(f"Container App {name} {'updated' if exists else 'created'}")

    def deploy(self, cfg, rendered, ctx):
        checksum = rendered.checksum()
        registry_secret = {"name": "registry-password", "value": cfg.get("REGISTRY_PASSWORD")}
        external = CRED_KEYS if rendered.external_credentials else ()
        orch_secrets = self._secret_entries(cfg, self._app(cfg, "orchestrator"), rendered.orch_secrets, external)
        self._apply(cfg, ctx, "orchestrator", self._spec(cfg, "orchestrator", 8080, "/", rendered.orch_config,
                                                         orch_secrets + [registry_secret], checksum))
        if cfg.admin_enabled:
            admin_external = ("SECRET_KEY",) if rendered.external_credentials else ()
            admin_secrets = self._secret_entries(cfg, self._app(cfg, "admin-console"), rendered.admin_secrets, admin_external)
            self._apply(cfg, ctx, "admin-console", self._spec(
                cfg, "admin-console", 8081, "/health", rendered.admin_config, admin_secrets + [registry_secret], checksum,
                command=["python", "/app/admin_console/admin_main.py"]))

    # --- verification -------------------------------------------------------
    def _fqdn(self, cfg, component):
        app = self._json(cfg, "containerapp", "show", "--name", self._app(cfg, component), "--resource-group",
                         self._rg(cfg), check=False, log_output=False) or {}
        return ((app.get("properties") or {}).get("configuration") or {}).get("ingress", {}).get("fqdn")

    def _revision_check(self, cfg, component):
        name = self._app(cfg, component)
        info(f"Waiting for {name} to become healthy (up to 10 minutes) ...")
        deadline = time.time() + 600
        while True:
            revisions = self._json(cfg, "containerapp", "revision", "list", "--name", name, "--resource-group",
                                   self._rg(cfg), check=False, log_output=False) or []
            active = [r for r in revisions if (r.get("properties") or {}).get("active")]
            latest = max(active, key=lambda r: r["properties"].get("createdTime", ""), default={}).get("properties", {})
            health, state = latest.get("healthState"), latest.get("runningState")
            if health == "Healthy" and state in ("Running", "RunningAtMaxScale"):
                return Check(f"Container App {name}", PASS, f"revision healthy ({state})")
            if state in ("Failed", "Degraded") or time.time() > deadline:
                return Check(f"Container App {name}", FAIL, f"revision health={health} state={state}; "
                             f"logs: az containerapp logs show -n {name} -g {self._rg(cfg)}")
            time.sleep(15)

    def verify(self, cfg, rendered, ctx):
        checks = [self._revision_check(cfg, "orchestrator")]
        if cfg.admin_enabled:
            checks.append(self._revision_check(cfg, "admin-console"))
        if any(c.status == FAIL for c in checks):
            return checks
        if cfg.get("ACA_INGRESS").lower() != "external":
            checks.append(Check("HTTP checks", SKIP, "internal ingress is not reachable from this machine"))
            return checks
        orch_url = f"https://{self._fqdn(cfg, 'orchestrator')}"
        checks.append(http_check("Orchestrator API", orch_url + "/", timeout=180))
        if rendered.external_credentials:
            checks.append(Check("OAuth2 client token", SKIP, "credentials are managed externally"))
        else:
            checks.append(oauth_check(orch_url, ctx.plaintext.get("OAUTH2_CLIENT_ID"), ctx.plaintext.get("OAUTH2_CLIENT_SECRET")))
        if cfg.admin_enabled:
            admin_url = f"https://{self._fqdn(cfg, 'admin-console')}"
            checks.append(http_check("Admin Console", admin_url + "/health", timeout=180))
            if not rendered.external_credentials:
                checks.append(admin_login_check(admin_url, ctx.plaintext.get("ADMIN_PASSWORD")))
        return checks

    def urls(self, cfg):
        urls = []
        for label, component in (("Orchestrator", "orchestrator"), ("Admin Console", "admin-console")):
            if component == "admin-console" and not cfg.admin_enabled:
                continue
            fqdn = self._fqdn(cfg, component)
            urls.append((label, f"https://{fqdn}" if fqdn else "(not available)"))
        return urls
