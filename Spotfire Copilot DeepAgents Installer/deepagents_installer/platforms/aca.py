"""Azure Container Apps. Postgres and Redis run as extra containers in the same app."""

import json
import os
import time
from urllib.parse import quote

from .. import registry
from ..config import PG_DB, PG_IMAGE, PG_USER, REDIS_IMAGE, is_secret
from ..util import info, ok, run, secret_tempfile, write_private
from . import Platform

PGDATA = "/var/lib/postgresql/data/pgdata"


def _secret_name(env_key):
    return env_key.lower().replace("_", "-")


class AcaPlatform(Platform):
    key = "aca"
    label = "Azure Container Apps"
    tools = (("az", "Install the Azure CLI and run 'az login'."),)

    def __init__(self, out_dir):
        super().__init__(out_dir)
        self.env_id = None
        self.location = None
        self.vault_uri = None

    def _az(self, cfg, *args):
        cmd = ["az", *args, "--only-show-errors", "-o", "json"]
        if cfg.get("AZURE_SUBSCRIPTION") and args[0] != "extension":
            cmd += ["--subscription", cfg.get("AZURE_SUBSCRIPTION")]
        return cmd

    def _json(self, cfg, *args, check=True, log_output=True):
        result = run(self._az(cfg, *args), check=check, log_output=log_output, timeout=600)
        if result.returncode != 0:
            return None
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def _app(self, cfg):
        return cfg.get("ACA_APP_NAME")

    def _rg(self, cfg):
        return cfg.get("AZURE_RESOURCE_GROUP")

    def _sidecars(self, cfg):
        return cfg.postgres_container or cfg.redis_container

    def validate(self, cfg, report):
        where = os.path.basename(cfg.platform_path)
        for key in ("AZURE_RESOURCE_GROUP", "ACA_ENVIRONMENT", "ACA_APP_NAME", "REGISTRY_USERNAME", "REGISTRY_PASSWORD"):
            if not cfg.get(key):
                report.error(f"{key} is required in {where}")
        if (cfg.get("ACA_INGRESS") or "").lower() not in ("external", "internal"):
            report.error(f"ACA_INGRESS must be external or internal ({where})")
        if cfg.get("ACA_KEYVAULT_NAME") and not cfg.get("ACA_IDENTITY_RESOURCE_ID"):
            report.error(f"ACA_IDENTITY_RESOURCE_ID is required in {where} to read secrets from Azure Key Vault")
        if cfg.postgres_container and not cfg.get("ACA_STORAGE_NAME"):
            report.warn("Postgres runs without Azure Files storage: conversation history is lost when the app restarts")
        if cfg.server_value("AGENTS_OVERLAY_MANIFEST"):
            report.error("Overlays are not supported on Container Apps by this installer; use Docker Compose or Kubernetes")

    def preflight(self, cfg, report, ctx):
        account = self._json(cfg, "account", "show", check=False)
        if not account:
            report.error("Azure CLI is not signed in (run 'az login')")
            return
        ok(f"Azure subscription {account.get('name')}")
        if run(["az", "extension", "show", "--name", "containerapp", "--only-show-errors"], check=False).returncode != 0:
            report.error("The Azure CLI 'containerapp' extension is missing: az extension add --name containerapp")
            return
        env = self._json(cfg, "containerapp", "env", "show", "--name", cfg.get("ACA_ENVIRONMENT"),
                         "--resource-group", self._rg(cfg), check=False)
        if env is None:
            report.error(f"Container Apps environment '{cfg.get('ACA_ENVIRONMENT')}' not found in {self._rg(cfg)}")
        else:
            self.env_id, self.location = env["id"], env["location"]
            ok(f"Container Apps environment {cfg.get('ACA_ENVIRONMENT')} ({self.location})")
            if cfg.postgres_container and cfg.get("ACA_STORAGE_NAME"):
                storage = self._json(cfg, "containerapp", "env", "storage", "show", "--name", cfg.get("ACA_ENVIRONMENT"),
                                     "--resource-group", self._rg(cfg), "--storage-name", cfg.get("ACA_STORAGE_NAME"),
                                     check=False)
                if storage is None:
                    report.error(f"Storage '{cfg.get('ACA_STORAGE_NAME')}' is not added to the Container Apps environment")
        if cfg.get("ACA_KEYVAULT_NAME"):
            vault = self._json(cfg, "keyvault", "show", "--name", cfg.get("ACA_KEYVAULT_NAME"), check=False)
            if vault is None:
                report.error(f"Key Vault '{cfg.get('ACA_KEYVAULT_NAME')}' not found or not accessible")
            else:
                self.vault_uri = vault["properties"]["vaultUri"]
        if registry.check_image(cfg, report):
            ok(f"Image available: {cfg.image}")

    def postgres_url(self, cfg):
        return f"postgresql://{PG_USER}:{quote(cfg.get('DEEPAGENTS_POSTGRES_PASSWORD'), safe='')}@localhost:5432/{PG_DB}"

    def redis_url(self, cfg):
        return "redis://localhost:6379/0"

    def _existing_secrets(self, cfg):
        secrets = self._json(cfg, "containerapp", "secret", "list", "--name", self._app(cfg), "--resource-group",
                             self._rg(cfg), "--show-values", check=False, log_output=False) or []
        return {s.get("name"): s.get("value") for s in secrets}

    def fetch_existing_token(self, cfg):
        return self._existing_secrets(cfg).get(_secret_name("A2A_BEARER_TOKENS"))

    def fetch_existing_postgres_password(self, cfg):
        return self._existing_secrets(cfg).get(_secret_name("POSTGRES_PASSWORD"))

    def plan(self, cfg):
        sidecars = [n for n, used in (("Postgres", cfg.postgres_container), ("Redis", cfg.redis_container)) if used]
        store = f"Key Vault {cfg.get('ACA_KEYVAULT_NAME')}" if cfg.get("ACA_KEYVAULT_NAME") else "Container App secrets"
        return [f"Container App {self._app(cfg)} in {self._rg(cfg)} / {cfg.get('ACA_ENVIRONMENT')}"
                + (f" with {' and '.join(sidecars)} in the same app" if sidecars else ""),
                f"Secrets stored in {store}"]

    def _secret_entries(self, cfg, secrets):
        entries = []
        vault = cfg.get("ACA_KEYVAULT_NAME")
        for key, value in secrets.items():
            name = _secret_name(key)
            if vault:
                kv_name = f"{self._app(cfg)}-{name}"
                with secret_tempfile(str(value)) as path:
                    run(self._az(cfg, "keyvault", "secret", "set", "--vault-name", vault, "--name", kv_name,
                                 "--file", path, "--encoding", "utf-8"), log_output=False)
                entries.append({"name": name, "keyVaultUrl": f"{self.vault_uri}secrets/{kv_name}",
                                "identity": cfg.get("ACA_IDENTITY_RESOURCE_ID")})
            else:
                entries.append({"name": name, "value": str(value)})
        return entries

    def spec(self, cfg, env, secret_entries, checksum):
        config = {k: v for k, v in env.items() if not is_secret(k)}
        server = {
            "name": "deepagents",
            "image": cfg.image,
            "env": [{"name": k, "value": str(v)} for k, v in config.items()]
                   + [{"name": "COPILOT_CONFIG_CHECKSUM", "value": checksum}]
                   + [{"name": k, "secretRef": _secret_name(k)} for k in env if is_secret(k)],
            "resources": {"cpu": float(cfg.get("ACA_CPU")), "memory": cfg.get("ACA_MEMORY")},
            "probes": [
                {"type": "Startup", "httpGet": {"path": "/healthz", "port": 8000}, "periodSeconds": 10,
                 "failureThreshold": 30, "timeoutSeconds": 5},
                {"type": "Liveness", "httpGet": {"path": "/healthz", "port": 8000}, "periodSeconds": 30,
                 "failureThreshold": 3, "timeoutSeconds": 5},
            ],
        }
        containers = [server]
        volumes = []
        if cfg.postgres_container:
            postgres = {
                "name": "postgres",
                "image": PG_IMAGE,
                "env": [{"name": "POSTGRES_DB", "value": PG_DB}, {"name": "POSTGRES_USER", "value": PG_USER},
                        {"name": "PGDATA", "value": PGDATA},
                        {"name": "POSTGRES_PASSWORD", "secretRef": _secret_name("POSTGRES_PASSWORD")}],
                "resources": {"cpu": 0.5, "memory": "1Gi"},
            }
            if cfg.get("ACA_STORAGE_NAME"):
                volumes.append({"name": "pgdata", "storageType": "NfsAzureFile", "storageName": cfg.get("ACA_STORAGE_NAME")})
                postgres["volumeMounts"] = [{"volumeName": "pgdata", "mountPath": "/var/lib/postgresql/data"}]
            containers.append(postgres)
        if cfg.redis_container:
            containers.append({"name": "redis", "image": REDIS_IMAGE, "resources": {"cpu": 0.25, "memory": "0.5Gi"}})
        replicas = 1 if self._sidecars(cfg) else int(cfg.get("ACA_REPLICAS"))
        template = {"containers": containers, "scale": {"minReplicas": 1, "maxReplicas": replicas}}
        if volumes:
            template["volumes"] = volumes
        spec = {
            "location": self.location,
            "properties": {
                "managedEnvironmentId": self.env_id,
                "configuration": {
                    "activeRevisionsMode": "Single",
                    "ingress": {"external": cfg.get("ACA_INGRESS").lower() == "external", "targetPort": 8000,
                                "transport": "auto", "allowInsecure": False},
                    "secrets": secret_entries + [{"name": "registry-password", "value": cfg.get("REGISTRY_PASSWORD")}],
                    "registries": [{"server": cfg.get("REGISTRY_SERVER"), "username": cfg.get("REGISTRY_USERNAME"),
                                    "passwordSecretRef": "registry-password"}],
                },
                "template": template,
            },
        }
        if cfg.get("ACA_IDENTITY_RESOURCE_ID"):
            spec["identity"] = {"type": "UserAssigned",
                                "userAssignedIdentities": {cfg.get("ACA_IDENTITY_RESOURCE_ID"): {}}}
        return spec

    def deploy(self, cfg, env, ctx):
        from ..render import checksum

        secrets = {k: v for k, v in env.items() if is_secret(k)}
        if cfg.postgres_container:
            secrets["POSTGRES_PASSWORD"] = cfg.get("DEEPAGENTS_POSTGRES_PASSWORD")
        spec = self.spec(cfg, env, self._secret_entries(cfg, secrets), checksum(env))
        redacted = json.loads(json.dumps(spec))
        for entry in redacted["properties"]["configuration"]["secrets"]:
            if "value" in entry:
                entry["value"] = "****"
        write_private(os.path.join(self.out_dir, "aca-app.json"), json.dumps(redacted, indent=2) + "\n")

        name = self._app(cfg)
        exists = self._json(cfg, "containerapp", "show", "--name", name, "--resource-group", self._rg(cfg),
                            check=False, log_output=False) is not None
        info(f"{'Updating' if exists else 'Creating'} Container App {name} ...")
        with secret_tempfile(json.dumps(spec), ".yaml") as path:
            run(self._az(cfg, "containerapp", "update" if exists else "create", "--name", name,
                         "--resource-group", self._rg(cfg), "--yaml", path), log_output=False)
        ok(f"Container App {name} {'updated' if exists else 'created'}")

    def status(self, cfg, ctx):
        name = self._app(cfg)
        info(f"Waiting for {name} to start (up to 10 minutes) ...")
        deadline = time.time() + 600
        while True:
            revisions = self._json(cfg, "containerapp", "revision", "list", "--name", name, "--resource-group",
                                   self._rg(cfg), check=False, log_output=False) or []
            active = [r for r in revisions if (r.get("properties") or {}).get("active")]
            latest = max(active, key=lambda r: r["properties"].get("createdTime", ""), default={}).get("properties", {})
            state = latest.get("runningState")
            if state in ("Running", "RunningAtMaxScale"):
                break
            if state in ("Failed", "Degraded") or time.time() > deadline:
                return False, [("Container App", f"{name}: {state or 'not running'}"),
                               ("Logs", f"az containerapp logs show -n {name} -g {self._rg(cfg)} --container deepagents")]
            time.sleep(15)
        app = self._json(cfg, "containerapp", "show", "--name", name, "--resource-group", self._rg(cfg),
                         check=False, log_output=False) or {}
        fqdn = (((app.get("properties") or {}).get("configuration") or {}).get("ingress") or {}).get("fqdn")
        rows = [("Container App", f"{name}: {state}"),
                ("Address inside the environment", f"http://{name}")]
        if fqdn:
            rows.append(("Ingress address", f"https://{fqdn}"))
        return True, rows
