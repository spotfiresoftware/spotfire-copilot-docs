"""Kubernetes deployment with the copilot-deepagents-server-oss-stack Helm chart."""

import base64
import io
import json
import os
import tarfile
from urllib.parse import quote

from .. import registry
from ..config import PG_DB, PG_USER, positive_int
from ..util import InstallerError, info, ok, run, run_stream, secret_tempfile, warn, write_private
from . import Platform

APP_CHART = "copilot-deepagents-server-oss"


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

    def _ns(self, cfg):
        return cfg.get("K8S_NAMESPACE")

    def _release(self, cfg):
        return cfg.get("K8S_RELEASE_NAME")

    def _secret_name(self, cfg):
        return f"{self._release(cfg)}-env"

    def app_name(self, cfg):
        return _fullname(self._release(cfg), APP_CHART)

    def _kubectl(self, cfg, *args):
        cmd = ["kubectl"] + (["--context", cfg.get("K8S_CONTEXT")] if cfg.get("K8S_CONTEXT") else [])
        return cmd + ["-n", self._ns(cfg), *args]

    def _helm(self, cfg, *args):
        cmd = ["helm", *args, "-n", self._ns(cfg)]
        return cmd + (["--kube-context", cfg.get("K8S_CONTEXT")] if cfg.get("K8S_CONTEXT") else [])

    def _chart_parts(self, cfg):
        ref = cfg.get("K8S_CHART")
        if not ref.startswith("oci://"):
            return None, None
        server, _, repository = ref[len("oci://"):].partition("/")
        return server, repository

    def _overlay_dir(self, cfg):
        value = cfg.get("OVERLAY_DIR")
        return os.path.abspath(os.path.expanduser(value)) if value else None

    def validate(self, cfg, report):
        where = os.path.basename(cfg.platform_path)
        positive_int(cfg, report, "K8S_REPLICAS", where)
        ingress = (cfg.get("K8S_INGRESS_CLASS") or "none").lower()
        if ingress not in ("none", "nginx", "alb"):
            report.error(f"K8S_INGRESS_CLASS must be none, nginx or alb ({where})")
        elif ingress != "none" and not cfg.get("K8S_INGRESS_HOST"):
            report.error(f"K8S_INGRESS_HOST is required in {where} when K8S_INGRESS_CLASS={ingress}")
        approved = cfg.versions.get("chart_compatibility", {}).get(cfg.get("K8S_CHART_VERSION"))
        if approved is None or cfg.get("IMAGE_TAG") not in approved:
            message = (f"Image {cfg.get('IMAGE_TAG')} with chart {cfg.get('K8S_CHART_VERSION')} is not an approved "
                       "combination in versions.json")
            if cfg.allow_unlisted:
                report.warn(message)
            else:
                report.error(message + ". Use --allow-unlisted-versions to override")
        overlay = self._overlay_dir(cfg)
        if cfg.server_value("AGENTS_OVERLAY_MANIFEST") and not overlay:
            report.error(f"AGENTS_OVERLAY_MANIFEST is set: set OVERLAY_DIR in {where} to your overlay folder")
        if overlay and not os.path.isfile(os.path.join(overlay, "agents.yaml")):
            report.error(f"OVERLAY_DIR {overlay} has no agents.yaml")

    def preflight(self, cfg, report, ctx):
        version = run(self._kubectl(cfg, "version", "--request-timeout=15s", "-o", "json"), check=False)
        if version.returncode != 0:
            report.error("Cannot reach the Kubernetes cluster with kubectl: "
                         + ((version.stderr or "").strip().splitlines() or ["unknown error"])[-1])
            return
        ok("Cluster reachable")
        for verb, resource in (("create", "secrets"), ("create", "deployments"), ("create", "statefulsets")):
            if run(self._kubectl(cfg, "auth", "can-i", verb, resource), check=False).stdout.strip() != "yes":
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
        elif run(self._kubectl(cfg, "get", "secret", cfg.get("K8S_IMAGE_PULL_SECRET")), check=False).returncode != 0:
            report.error(f"Image pull Secret '{cfg.get('K8S_IMAGE_PULL_SECRET')}' not found in {self._ns(cfg)}. "
                         "Set REGISTRY_USERNAME / REGISTRY_PASSWORD so the installer creates it")

    def postgres_url(self, cfg):
        host = _fullname(self._release(cfg), "postgresql")
        password = quote(cfg.get("DEEPAGENTS_POSTGRES_PASSWORD"), safe="")
        return f"postgresql://{PG_USER}:{password}@{host}:5432/{PG_DB}"

    def redis_url(self, cfg):
        return f"redis://{_fullname(self._release(cfg), 'redis')}:6379/0"

    def _read_secret(self, cfg, name, key):
        result = run(self._kubectl(cfg, "get", "secret", name, "-o", "json"), check=False, log_output=False)
        if result.returncode != 0:
            return None
        value = json.loads(result.stdout).get("data", {}).get(key)
        return base64.b64decode(value).decode("utf-8") if value else None

    def fetch_existing_token(self, cfg):
        return self._read_secret(cfg, self._secret_name(cfg), "A2A_BEARER_TOKENS")

    def fetch_existing_postgres_password(self, cfg):
        return self._read_secret(cfg, _fullname(self._release(cfg), "postgresql"), "POSTGRES_PASSWORD")

    def plan(self, cfg):
        lines = [f"Helm release '{self._release(cfg)}' (chart {cfg.get('K8S_CHART_VERSION')}) in namespace '{self._ns(cfg)}'",
                 f"Kubernetes Secret '{self._secret_name(cfg)}' with the server environment"]
        if cfg.postgres_container:
            lines.append(f"In-cluster Postgres ({cfg.get('K8S_POSTGRES_SIZE')} volume)")
        if cfg.redis_container:
            lines.append(f"In-cluster Redis ({cfg.get('K8S_REDIS_SIZE')} volume)")
        return lines

    def _overlay_archive(self, folder):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
            tar.add(folder, arcname=".")
        return base64.b64encode(buffer.getvalue()).decode("ascii")

    def values(self, cfg, env, checksum):
        ingress_class = (cfg.get("K8S_INGRESS_CLASS") or "none").lower()
        ingress = {"enabled": False}
        if ingress_class != "none":
            host = cfg.get("K8S_INGRESS_HOST")
            ingress = {"enabled": True, "className": ingress_class,
                       "hosts": [{"host": host, "paths": [{"path": "/", "pathType": "Prefix"}]}],
                       "tls": [{"hosts": [host], "secretName": cfg.get("K8S_TLS_SECRET")}] if cfg.get("K8S_TLS_SECRET") else []}
        app = {
            "image": {"registry": cfg.get("REGISTRY_SERVER"), "repository": cfg.get("IMAGE_REPOSITORY"),
                      "tag": cfg.get("IMAGE_TAG")},
            "imagePullSecrets": [{"name": cfg.get("K8S_IMAGE_PULL_SECRET")}],
            "replicaCount": int(cfg.get("K8S_REPLICAS")),
            "podAnnotations": {"copilot.spotfire.com/config-checksum": checksum},
            # The Secret below carries the full environment and overrides the chart ConfigMap.
            "config": {
                "deepagentsModel": env.get("DEEPAGENTS_MODEL", ""),
                "agentsEnabled": env.get("AGENTS_ENABLED", ""),
                "agentsDisabled": env.get("AGENTS_DISABLED", ""),
                "a2aAuthMode": env.get("A2A_AUTH_MODE", "bearer"),
                "a2aAuthPublicCard": env.get("A2A_AUTH_PUBLIC_CARD", "false"),
                "publicBaseUrl": env.get("PUBLIC_BASE_URL", ""),
                "logLevel": env.get("LOG_LEVEL", "INFO"),
                "postgresUrl": "",
                "redisUrl": "",
            },
            "secret": {"create": False, "existingSecretName": self._secret_name(cfg)},
            "ingress": ingress,
        }
        overlay = self._overlay_dir(cfg)
        if overlay:
            app["overlays"] = {"enabled": True, "archiveBase64": self._overlay_archive(overlay)}
        storage = cfg.get("K8S_STORAGE_CLASS") or ""
        values = {
            APP_CHART: app,
            "postgresql": {"enabled": cfg.postgres_container},
            "redis": {"enabled": cfg.redis_container},
        }
        if cfg.postgres_container:
            values["postgresql"].update({
                "postgres": {"database": PG_DB, "username": PG_USER},
                "persistence": {"enabled": True, "size": cfg.get("K8S_POSTGRES_SIZE"), "storageClass": storage},
            })
        if cfg.redis_container:
            values["redis"]["persistence"] = {"enabled": True, "size": cfg.get("K8S_REDIS_SIZE"), "storageClass": storage}
        return values

    def _apply(self, cfg, manifest):
        run(self._kubectl(cfg, "apply", "-f", "-"), input_text=json.dumps(manifest))

    def deploy(self, cfg, env, ctx):
        from ..render import checksum

        ns = self._ns(cfg)
        if run(self._kubectl(cfg, "get", "namespace", ns), check=False).returncode != 0:
            run(["kubectl"] + (["--context", cfg.get("K8S_CONTEXT")] if cfg.get("K8S_CONTEXT") else [])
                + ["create", "namespace", ns])
            ok(f"Created namespace {ns}")
        labels = {"app.kubernetes.io/managed-by": "spotfire-copilot-deepagents-installer"}
        if cfg.get("REGISTRY_USERNAME"):
            user, password = cfg.get("REGISTRY_USERNAME"), cfg.get("REGISTRY_PASSWORD")
            auth = {"auths": {cfg.get("REGISTRY_SERVER"): {"username": user, "password": password,
                                                           "auth": _b64(f"{user}:{password}")}}}
            self._apply(cfg, {"apiVersion": "v1", "kind": "Secret", "type": "kubernetes.io/dockerconfigjson",
                              "metadata": {"name": cfg.get("K8S_IMAGE_PULL_SECRET"), "labels": labels},
                              "data": {".dockerconfigjson": _b64(json.dumps(auth))}})
            ok(f"Image pull Secret '{cfg.get('K8S_IMAGE_PULL_SECRET')}' applied")
        self._apply(cfg, {"apiVersion": "v1", "kind": "Secret", "type": "Opaque",
                          "metadata": {"name": self._secret_name(cfg), "labels": labels},
                          "stringData": {k: str(v) for k, v in env.items()}})
        ok(f"Secret '{self._secret_name(cfg)}' applied")

        values = self.values(cfg, env, checksum(env))
        values_path = os.path.join(self.out_dir, "kubernetes-values.json")
        write_private(values_path, json.dumps(values, indent=2) + "\n")
        ok(f"Wrote {values_path} (no secrets)")
        if cfg.get("REGISTRY_USERNAME"):
            server, _ = self._chart_parts(cfg)
            if server:
                run(["helm", "registry", "login", server, "--username", cfg.get("REGISTRY_USERNAME"), "--password-stdin"],
                    input_text=cfg.get("REGISTRY_PASSWORD"))
        cmd = self._helm(cfg, "upgrade", "--install", self._release(cfg), cfg.get("K8S_CHART"),
                         "--version", cfg.get("K8S_CHART_VERSION"), "-f", values_path, "--wait", "--timeout", "15m")
        info(f"helm upgrade --install {self._release(cfg)} (this can take several minutes) ...")
        try:
            if cfg.postgres_container:
                secret_values = json.dumps({"postgresql": {"postgres": {"password": cfg.get("DEEPAGENTS_POSTGRES_PASSWORD")}}})
                with secret_tempfile(secret_values, ".json") as path:
                    run_stream(cmd + ["-f", path])
            else:
                run_stream(cmd)
        except InstallerError as exc:
            warn(str(exc).splitlines()[-1])

    def status(self, cfg, ctx):
        name = self.app_name(cfg)
        result = run(self._kubectl(cfg, "rollout", "status", f"deployment/{name}", "--timeout=300s"), check=False)
        pods = run(self._kubectl(cfg, "get", "pods", "-l", f"app.kubernetes.io/instance={self._release(cfg)}",
                                 "--no-headers"), check=False).stdout.strip().splitlines()
        rows = [("Deployment", f"{name}: {'rolled out' if result.returncode == 0 else 'NOT ready'}"),
                ("Pods", "; ".join(" ".join(p.split()[:3]) for p in pods) or "none")]
        if result.returncode != 0:
            rows.append(("Logs", f"kubectl -n {self._ns(cfg)} logs deploy/{name}"))
            return False, rows
        rows.append(("In-cluster address", f"http://{name}.{self._ns(cfg)}.svc.cluster.local:8000"))
        if (cfg.get("K8S_INGRESS_CLASS") or "none") != "none":
            scheme = "https" if cfg.get("K8S_TLS_SECRET") else "http"
            rows.append(("Ingress address", f"{scheme}://{cfg.get('K8S_INGRESS_HOST')}"))
        return True, rows
