"""Kubernetes deployment with the official orchestrator-stack Helm chart."""

import base64
import json
import os
import subprocess
import time

from .. import registry
from ..config import VERTEX_CREDENTIALS_MOUNT, positive_int
from ..health import FAIL, PASS, SKIP, Check, admin_login_check, free_port, http_check, oauth_check
from ..util import InstallerError, info, ok, run, run_stream, secret_tempfile, warn, which, write_private
from . import Platform

ORCH_SECRET, ADMIN_SECRET, GCP_SECRET = "copilot-orchestrator", "copilot-admin-console", "copilot-gcp-credentials"

# Orchestrator chart `config.*` keys and the env var each one renders into the chart ConfigMap.
CHART_CONFIG = {
    "LOG_LEVEL": "logLevel", "ACCESS_TOKEN_EXPIRE_DAYS": "accessTokenExpireDays",
    "KNOWLEDGE_BASE_ENABLED": "knowledgeBaseEnabled", "KNOWLEDGE_BASE_URL": "knowledgeBaseUrl",
    "LITELLM_MODEL": "litellmModel", "MULTI_MODAL_MODEL_NAME": "multiModalModelName",
    "CHAT_COMPLEX_MODEL_NAME": "chatComplexModelName", "CHAT_SIMPLE_MODEL_NAME": "chatSimpleModelName",
    "COMPLETIONS_MODEL_NAME": "completionsModelName", "EMBEDDING_MODEL_NAME": "embeddingModelName",
    "AWS_REGION": "awsRegion", "PROJECT_ID": "projectId", "LOCATION_ID": "locationId",
    "MODEL_PLUGIN_ENTRY_POINT": "modelPluginEntryPoint",
    "SECONDARY_MODEL_PLUGIN_ENTRY_POINT": "secondaryModelPluginEntryPoint",
    "EMBEDDINGS_PLUGIN_ENTRY_POINT": "embeddingsPluginEntryPoint",
    "RETRIEVER_PLUGIN_ENTRY_POINT": "retrieverPluginEntryPoint",
    "LANGCHAIN_TRACING_V2": "langchainTracingV2",
    "OPENAI_API_TYPE": "openaiApiType", "OPENAI_API_VERSION": "openaiApiVersion",
    "AZURE_OPENAI_ENDPOINT": "azureOpenaiEndpoint",
    "AZURE_COGNITIVE_SEARCH_SERVICE_NAME": "azureCognitiveSearchServiceName",
}
for _cat in ("FAST", "LARGE", "VISION", "CODE", "REASONING"):
    for _prefix, _camel in (("BEDROCK", "bedrock"), ("GEMINI", "gemini"), ("AZURE", "azure")):
        CHART_CONFIG[f"{_prefix}_{_cat}_MODEL"] = f"{_camel}{_cat.title()}Model"
        CHART_CONFIG[f"{_prefix}_{_cat}_TEMPERATURE"] = f"{_camel}{_cat.title()}Temperature"
# Chart defaults that must be blanked unless set, otherwise they override MODEL_NAME or enable features.
BLANK_UNLESS_SET = [k for k in CHART_CONFIG if k.endswith("_MODEL") or k.endswith("_MODEL_NAME")] + [
    "LITELLM_MODEL", "AWS_REGION", "PROJECT_ID", "LOCATION_ID", "OPENAI_API_TYPE", "OPENAI_API_VERSION",
    "AZURE_OPENAI_ENDPOINT", "KNOWLEDGE_BASE_URL", "AZURE_COGNITIVE_SEARCH_SERVICE_NAME",
]
FORCED = {"KNOWLEDGE_BASE_ENABLED": "false"}
ALB_DEFAULT_ANNOTATIONS = (
    "alb.ingress.kubernetes.io/scheme",
    "alb.ingress.kubernetes.io/target-type",
    "alb.ingress.kubernetes.io/listen-ports",
)


def _fullname(release, chart):
    name = release if chart in release else f"{release}-{chart}"
    return name[:63].rstrip("-")


def _b64(value):
    return base64.b64encode(value.encode("utf-8")).decode("ascii")


class KubernetesPlatform(Platform):
    key = "kubernetes"
    label = "Kubernetes (Helm)"
    tools = (
        ("kubectl", "Install kubectl and configure access to the cluster."),
        ("helm", "Install Helm 3.8 or later (https://helm.sh/docs/intro/install/)."),
    )
    supports_db_create = True

    # --- naming -------------------------------------------------------------
    def _ns(self, cfg):
        return cfg.get("K8S_NAMESPACE")

    def _release(self, cfg):
        return cfg.get("K8S_RELEASE_NAME")

    def orch_name(self, cfg):
        return _fullname(self._release(cfg), "orchestrator")

    def admin_name(self, cfg):
        # The umbrella chart aliases the console sub-chart, so its resources are named after the lowercased alias.
        return _fullname(self._release(cfg), "orchestratorconsole")

    def _kubectl(self, cfg, *args):
        cmd = ["kubectl"]
        if cfg.get("K8S_CONTEXT"):
            cmd += ["--context", cfg.get("K8S_CONTEXT")]
        return cmd + ["-n", self._ns(cfg), *args]

    def _helm(self, cfg, *args):
        cmd = ["helm", *args, "-n", self._ns(cfg)]
        if cfg.get("K8S_CONTEXT"):
            cmd += ["--kube-context", cfg.get("K8S_CONTEXT")]
        return cmd

    def _chart_parts(self, cfg):
        ref = cfg.get("K8S_CHART")
        if not ref.startswith("oci://"):
            return None, None
        server, _, repository = ref[len("oci://"):].partition("/")
        return server, repository

    # --- validation ---------------------------------------------------------
    def validate(self, cfg, report):
        where = os.path.basename(cfg.platform_path)
        for key in ("K8S_NAMESPACE", "K8S_RELEASE_NAME", "K8S_CHART", "K8S_CHART_VERSION"):
            report.require(cfg, key, where)
        for key in ("K8S_ORCHESTRATOR_REPLICAS", "K8S_ADMIN_CONSOLE_REPLICAS"):
            positive_int(cfg, report, key, where)
        ingress = (cfg.get("K8S_INGRESS_CLASS") or "none").lower()
        if ingress not in ("none", "nginx", "alb"):
            report.error(f"K8S_INGRESS_CLASS must be none, nginx or alb ({where})")
        elif ingress != "none":
            report.require(cfg, "K8S_ORCHESTRATOR_HOST", where, f"K8S_INGRESS_CLASS={ingress}")
            if cfg.admin_enabled:
                report.require(cfg, "K8S_ADMIN_CONSOLE_HOST", where, f"K8S_INGRESS_CLASS={ingress}")
        chart_version, tag = cfg.get("K8S_CHART_VERSION"), cfg.get("IMAGE_TAG")
        approved = cfg.versions.get("chart_compatibility", {}).get(chart_version)
        if approved is None or tag not in approved:
            message = (f"Image {tag} with chart {chart_version} is not an approved combination in versions.json"
                       + (f" (approved images for {chart_version}: {', '.join(approved)})" if approved else ""))
            if cfg.allow_unlisted:
                report.warn(message)
            else:
                report.error(message + ". Use --allow-unlisted-versions to override")

    def preflight(self, cfg, report, ctx):
        version = run(self._kubectl(cfg, "version", "--request-timeout=15s", "-o", "json"), check=False)
        if version.returncode != 0:
            report.error("Cannot reach the Kubernetes cluster with kubectl"
                         + (f" (context {cfg.get('K8S_CONTEXT')})" if cfg.get("K8S_CONTEXT") else "")
                         + ": " + (version.stderr.strip().splitlines() or ["unknown error"])[-1])
            return
        context = run(["kubectl", "config", "current-context"], check=False).stdout.strip()
        ok(f"Cluster reachable (context {cfg.get('K8S_CONTEXT') or context})")
        for verb, resource in (("create", "secrets"), ("create", "deployments"), ("create", "services")):
            can = run(self._kubectl(cfg, "auth", "can-i", verb, resource), check=False)
            if can.stdout.strip() != "yes":
                report.error(f"Your Kubernetes user cannot {verb} {resource} in namespace {self._ns(cfg)}")

        server, repository = self._chart_parts(cfg)
        if server:
            found, detail = registry.manifest_exists(server, repository, cfg.get("K8S_CHART_VERSION"),
                                                     cfg.get("REGISTRY_USERNAME"), cfg.get("REGISTRY_PASSWORD"))
            if not found and not cfg.get("REGISTRY_USERNAME"):
                found = run(["helm", "show", "chart", cfg.get("K8S_CHART"), "--version", cfg.get("K8S_CHART_VERSION")],
                            check=False, timeout=120).returncode == 0
            if found:
                ok(f"Helm chart available: {cfg.get('K8S_CHART')}:{cfg.get('K8S_CHART_VERSION')}")
            else:
                report.error(f"Helm chart {cfg.get('K8S_CHART')}:{cfg.get('K8S_CHART_VERSION')}: {detail}")

        if cfg.get("REGISTRY_USERNAME"):
            if registry.check_image(cfg, report):
                ok(f"Image available: {cfg.image}")
        else:
            exists = run(self._kubectl(cfg, "get", "secret", cfg.get("K8S_IMAGE_PULL_SECRET")), check=False)
            ns_exists = run(self._kubectl(cfg, "get", "namespace", self._ns(cfg)), check=False).returncode == 0
            if not ns_exists or exists.returncode != 0:
                report.error(f"Image pull Secret '{cfg.get('K8S_IMAGE_PULL_SECRET')}' not found in namespace "
                             f"{self._ns(cfg)}. Set REGISTRY_USERNAME / REGISTRY_PASSWORD so the installer creates it")

        if cfg.credentials_source == "external":
            ref = cfg.get("EXTERNAL_CREDENTIALS_REF")
            if run(self._kubectl(cfg, "get", "secret", ref), check=False).returncode != 0:
                report.error(f"External credentials Secret '{ref}' not found in namespace {self._ns(cfg)}")

        if not cfg.flag("POSTGRES_CREATE") and not ctx.options.skip_db_check:
            from ..health import tcp_reachable

            reachable, detail = tcp_reachable(cfg.get("POSTGRES_HOST"), cfg.get("POSTGRES_PORT"))
            if reachable:
                ok(f"PostgreSQL port reachable from this machine ({cfg.get('POSTGRES_HOST')}:{cfg.get('POSTGRES_PORT')})")
            else:
                report.warn(f"PostgreSQL {cfg.get('POSTGRES_HOST')}:{cfg.get('POSTGRES_PORT')} is not reachable from "
                            f"this machine ({detail}). This is expected for private databases; the pods must reach it.")

    # --- rendering ----------------------------------------------------------
    def database_host(self, cfg):
        if cfg.flag("POSTGRES_CREATE"):
            return _fullname(self._release(cfg), "postgresql")
        return cfg.get("POSTGRES_HOST")

    def orchestrator_internal_url(self, cfg):
        return f"http://{self.orch_name(cfg)}:80"

    def fetch_existing_credentials(self, cfg):
        result = run(self._kubectl(cfg, "get", "secret", ORCH_SECRET, "-o", "json"), check=False, log_output=False)
        if result.returncode != 0:
            return {}
        data = json.loads(result.stdout).get("data", {})
        keys = ("SECRET_KEY", "HASHED_ADMIN_PASSWORD", "OAUTH2_CLIENT_ID", "OAUTH2_CLIENT_SECRET_HASH")
        return {k: base64.b64decode(data[k]).decode("utf-8") for k in keys if k in data}

    def _ingress(self, cfg, host, tls_secret):
        ingress_class = (cfg.get("K8S_INGRESS_CLASS") or "none").lower()
        if ingress_class == "none":
            return {"enabled": False}
        value = {
            "enabled": True,
            "className": ingress_class,
            "hosts": [{"host": host, "paths": [{"path": "/", "pathType": "Prefix"}]}],
            "tls": [{"hosts": [host], "secretName": tls_secret}] if tls_secret else [],
        }
        if ingress_class != "alb":
            # Helm merges maps, so the chart's ALB annotations are removed by setting them to null.
            value["annotations"] = {key: None for key in ALB_DEFAULT_ANNOTATIONS}
        return value

    def values(self, cfg, rendered):
        checksum = rendered.checksum()
        pull = [{"name": cfg.get("K8S_IMAGE_PULL_SECRET")}]
        config, extra = {}, {}
        for key in BLANK_UNLESS_SET:
            config[CHART_CONFIG[key]] = ""
        for key, value in {**rendered.orch_config, **FORCED}.items():
            if key in CHART_CONFIG:
                config[CHART_CONFIG[key]] = str(value)
            else:
                extra[key] = str(value)
        config["extraEnv"] = extra

        orchestrator = {
            "replicaCount": int(cfg.get("K8S_ORCHESTRATOR_REPLICAS")),
            "imagePullSecrets": pull,
            "podAnnotations": {"copilot.spotfire.com/config-checksum": checksum},
            "config": config,
            "secret": {"create": False, "existingSecretName": ORCH_SECRET},
            "ingress": self._ingress(cfg, cfg.get("K8S_ORCHESTRATOR_HOST"), cfg.get("K8S_ORCHESTRATOR_TLS_SECRET")),
        }
        if rendered.external_credentials:
            orchestrator["extraEnvFrom"] = [{"secretRef": {"name": cfg.get("EXTERNAL_CREDENTIALS_REF")}}]
        if cfg.provider == "vertex_ai":
            mount_dir, file_name = os.path.split(VERTEX_CREDENTIALS_MOUNT)
            orchestrator["gcpCredentials"] = {"enabled": True, "secretName": GCP_SECRET,
                                              "mountPath": mount_dir, "fileName": file_name}

        console = {"enabled": cfg.admin_enabled}
        if cfg.admin_enabled:
            admin_extra = {k: str(v) for k, v in rendered.admin_config.items()
                           if k not in ("LOG_LEVEL", "ORCHESTRATOR_INTERNAL_URL", "HIDE_CONVERSATION_CONTENT")}
            console_config = {
                "logLevel": rendered.admin_config["LOG_LEVEL"],
                "orchestratorInternalUrl": rendered.admin_config["ORCHESTRATOR_INTERNAL_URL"],
                "extraEnv": admin_extra,
            }
            if "HIDE_CONVERSATION_CONTENT" in rendered.admin_config:
                console_config["hideConversationContent"] = rendered.admin_config["HIDE_CONVERSATION_CONTENT"]
            console.update({
                "replicaCount": int(cfg.get("K8S_ADMIN_CONSOLE_REPLICAS")),
                "imagePullSecrets": pull,
                "podAnnotations": {"copilot.spotfire.com/config-checksum": checksum},
                "config": console_config,
                "secret": {"create": False, "existingSecretName": ADMIN_SECRET},
                "ingress": self._ingress(cfg, cfg.get("K8S_ADMIN_CONSOLE_HOST"), cfg.get("K8S_ADMIN_CONSOLE_TLS_SECRET")),
            })
            if rendered.external_credentials:
                console["extraEnvFrom"] = [{"secretRef": {"name": cfg.get("EXTERNAL_CREDENTIALS_REF")}}]

        postgres = {"enabled": cfg.flag("POSTGRES_CREATE")}
        if postgres["enabled"]:
            postgres.update({
                "postgres": {"database": cfg.get("POSTGRES_DB"), "username": cfg.get("POSTGRES_USER")},
                "persistence": {"enabled": True, "size": cfg.get("K8S_POSTGRES_SIZE"),
                                "storageClass": cfg.get("K8S_POSTGRES_STORAGE_CLASS") or ""},
            })
        return {
            "global": {"orchestratorImage": {
                "repository": f"{cfg.get('REGISTRY_SERVER')}/{cfg.get('IMAGE_REPOSITORY')}",
                "tag": cfg.get("IMAGE_TAG"),
            }},
            "orchestrator": orchestrator,
            "orchestratorConsole": console,
            "postgresql": postgres,
        }

    def plan(self, cfg):
        lines = [f"Helm release '{self._release(cfg)}' (chart {cfg.get('K8S_CHART_VERSION')}) in namespace '{self._ns(cfg)}'",
                 f"Kubernetes Secrets '{ORCH_SECRET}'" + (f" and '{ADMIN_SECRET}'" if cfg.admin_enabled else "")]
        if cfg.flag("POSTGRES_CREATE"):
            lines.append(f"In-cluster PostgreSQL with a {cfg.get('K8S_POSTGRES_SIZE')} persistent volume")
        return lines

    # --- deployment ---------------------------------------------------------
    def _apply(self, cfg, manifest):
        run(self._kubectl(cfg, "apply", "-f", "-"), input_text=json.dumps(manifest))

    def _secret(self, name, string_data, labels=None, secret_type="Opaque", data=None):
        manifest = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": name, "labels": {"app.kubernetes.io/managed-by": "spotfire-copilot-installer",
                                                  **(labels or {})}},
            "type": secret_type,
        }
        if string_data is not None:
            manifest["stringData"] = string_data
        if data is not None:
            manifest["data"] = data
        return manifest

    def deploy(self, cfg, rendered, ctx):
        ns = self._ns(cfg)
        if run(self._kubectl(cfg, "get", "namespace", ns), check=False).returncode != 0:
            run(["kubectl"] + (["--context", cfg.get("K8S_CONTEXT")] if cfg.get("K8S_CONTEXT") else [])
                + ["create", "namespace", ns])
            ok(f"Created namespace {ns}")

        if cfg.get("REGISTRY_USERNAME"):
            auth = {"auths": {cfg.get("REGISTRY_SERVER"): {
                "username": cfg.get("REGISTRY_USERNAME"),
                "password": cfg.get("REGISTRY_PASSWORD"),
                "auth": _b64(f"{cfg.get('REGISTRY_USERNAME')}:{cfg.get('REGISTRY_PASSWORD')}"),
            }}}
            self._apply(cfg, self._secret(cfg.get("K8S_IMAGE_PULL_SECRET"), None,
                                          secret_type="kubernetes.io/dockerconfigjson",
                                          data={".dockerconfigjson": _b64(json.dumps(auth))}))
            ok(f"Image pull Secret '{cfg.get('K8S_IMAGE_PULL_SECRET')}' applied")

        self._apply(cfg, self._secret(ORCH_SECRET, {k: str(v) for k, v in rendered.orch_secrets.items()}))
        ok(f"Secret '{ORCH_SECRET}' applied")
        if cfg.admin_enabled:
            self._apply(cfg, self._secret(ADMIN_SECRET, {k: str(v) for k, v in rendered.admin_secrets.items()}))
            ok(f"Secret '{ADMIN_SECRET}' applied")
        if cfg.provider == "vertex_ai":
            with open(os.path.expanduser(cfg.get("VERTEX_CREDENTIALS_FILE")), "r", encoding="utf-8") as handle:
                key_json = handle.read()
            self._apply(cfg, self._secret(GCP_SECRET, {os.path.basename(VERTEX_CREDENTIALS_MOUNT): key_json}))
            ok(f"Secret '{GCP_SECRET}' applied")

        values = self.values(cfg, rendered)
        values_path = os.path.join(ctx.out_dir, "kubernetes-values.json")
        write_private(values_path, json.dumps(values, indent=2) + "\n")
        ok(f"Wrote {values_path} (no secrets)")

        if cfg.get("REGISTRY_USERNAME"):
            server, _ = self._chart_parts(cfg)
            if server:
                run(["helm", "registry", "login", server, "--username", cfg.get("REGISTRY_USERNAME"), "--password-stdin"],
                    input_text=cfg.get("REGISTRY_PASSWORD"))

        cmd = self._helm(cfg, "upgrade", "--install", self._release(cfg), cfg.get("K8S_CHART"),
                         "--version", cfg.get("K8S_CHART_VERSION"), "-f", values_path,
                         "--wait", "--timeout", "15m")
        info(f"helm upgrade --install {self._release(cfg)} (this can take several minutes) ...")
        if cfg.flag("POSTGRES_CREATE"):
            secret_values = json.dumps({"postgresql": {"postgres": {"password": cfg.get("POSTGRES_PASSWORD")}}})
            with secret_tempfile(secret_values, ".json") as path:
                self._run_helm(cmd + ["-f", path])
        else:
            self._run_helm(cmd)

    def _run_helm(self, cmd):
        try:
            run_stream(cmd)
        except InstallerError as exc:
            # A failed --wait still leaves the release in place; verification shows which pods are unhealthy.
            warn(str(exc).splitlines()[-1])

    # --- verification -------------------------------------------------------
    def _rollout(self, cfg, name):
        result = run(self._kubectl(cfg, "rollout", "status", f"deployment/{name}", "--timeout=300s"), check=False)
        if result.returncode == 0:
            return Check(f"Deployment {name}", PASS, "rolled out")
        pods = run(self._kubectl(cfg, "get", "pods", "-l", f"app.kubernetes.io/instance={self._release(cfg)}",
                                 "--no-headers"), check=False).stdout.strip().splitlines()
        return Check(f"Deployment {name}", FAIL, "not ready; pods: " + "; ".join(" ".join(p.split()[:3]) for p in pods)
                     + f" (kubectl -n {self._ns(cfg)} logs deploy/{name})")

    def _port_forward(self, cfg, service):
        port = free_port()
        cmd = [which("kubectl") or "kubectl"]
        if cfg.get("K8S_CONTEXT"):
            cmd += ["--context", cfg.get("K8S_CONTEXT")]
        cmd += ["-n", self._ns(cfg), "port-forward", f"svc/{service}", f"{port}:80"]
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(3)
        return proc, f"http://127.0.0.1:{port}"

    def verify(self, cfg, rendered, ctx):
        checks = [self._rollout(cfg, self.orch_name(cfg))]
        if cfg.admin_enabled:
            checks.append(self._rollout(cfg, self.admin_name(cfg)))
        if any(c.status == FAIL for c in checks):
            return checks

        procs = []
        try:
            proc, orch_url = self._port_forward(cfg, self.orch_name(cfg))
            procs.append(proc)
            checks.append(http_check("Orchestrator API (port-forward)", orch_url + "/", timeout=60))
            if cfg.admin_enabled:
                proc, admin_url = self._port_forward(cfg, self.admin_name(cfg))
                procs.append(proc)
                checks.append(http_check("Admin Console (port-forward)", admin_url + "/health", timeout=60))
                internal = rendered.admin_config["ORCHESTRATOR_INTERNAL_URL"]
                result = run(self._kubectl(cfg, "exec", f"deploy/{self.admin_name(cfg)}", "--", "curl", "-fsS",
                                           "-o", "/dev/null", internal + "/"), check=False, timeout=60)
                checks.append(Check("Admin Console -> Orchestrator", PASS if result.returncode == 0 else FAIL,
                                    f"{internal} reachable" if result.returncode == 0 else f"cannot reach {internal}"))
                if not rendered.external_credentials:
                    checks.append(admin_login_check(admin_url, ctx.plaintext.get("ADMIN_PASSWORD")))
            if rendered.external_credentials:
                checks.append(Check("OAuth2 client token", SKIP, "credentials are managed externally"))
            else:
                checks.append(oauth_check(orch_url, ctx.plaintext.get("OAUTH2_CLIENT_ID"),
                                          ctx.plaintext.get("OAUTH2_CLIENT_SECRET")))
        finally:
            for proc in procs:
                proc.terminate()
        for label, url in self.urls(cfg):
            if url.startswith("http") and (cfg.get("K8S_INGRESS_CLASS") or "none") != "none":
                path = "/health" if label == "Admin Console" else "/"
                check = http_check(f"{label} ingress", url + path, timeout=30)
                if check.status == FAIL:
                    check.status = "WARN"
                    check.detail += " (DNS / load balancer may still be provisioning)"
                checks.append(check)
        return checks

    def urls(self, cfg):
        if (cfg.get("K8S_INGRESS_CLASS") or "none") == "none":
            ns = self._ns(cfg)
            urls = [("Orchestrator", f"kubectl -n {ns} port-forward svc/{self.orch_name(cfg)} 8080:80")]
            if cfg.admin_enabled:
                urls.append(("Admin Console", f"kubectl -n {ns} port-forward svc/{self.admin_name(cfg)} 8081:80"))
            return urls
        orch_scheme = "https" if cfg.get("K8S_ORCHESTRATOR_TLS_SECRET") else "http"
        urls = [("Orchestrator", f"{orch_scheme}://{cfg.get('K8S_ORCHESTRATOR_HOST')}")]
        if cfg.admin_enabled:
            admin_scheme = "https" if cfg.get("K8S_ADMIN_CONSOLE_TLS_SECRET") else "http"
            urls.append(("Admin Console", f"{admin_scheme}://{cfg.get('K8S_ADMIN_CONSOLE_HOST')}"))
        return urls
