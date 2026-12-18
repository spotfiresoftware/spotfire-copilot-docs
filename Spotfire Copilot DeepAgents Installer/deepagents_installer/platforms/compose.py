"""Docker Compose (single host). Service and volume names match the legacy ecosystem script."""

import json
import os
import re
import time
from urllib.parse import quote

from .. import envfile, registry
from ..config import PG_DB, PG_IMAGE, PG_USER, REDIS_IMAGE, positive_int
from ..util import InstallerError, info, ok, run, run_stream, warn, write_private
from . import Platform

SERVER, PG, REDIS = "deepagents-oss", "deepagents-oss-postgres", "deepagents-oss-redis"
PG_VOLUME = "deepagents-oss-postgres-data"
PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def _q(value):
    return json.dumps(str(value))


class ComposePlatform(Platform):
    key = "compose"
    label = "Docker Compose"
    tools = (("docker", "Install Docker Engine (Linux) or Docker Desktop (Windows / macOS)."),)

    def _project(self, cfg):
        return cfg.get("COMPOSE_PROJECT_NAME")

    def _compose(self, cfg, *args):
        return ["docker", "compose", "-p", self._project(cfg), "-f", os.path.join(self.out_dir, "docker-compose.yml"), *args]

    def _overlay_dir(self, cfg):
        value = cfg.get("OVERLAY_DIR")
        return os.path.abspath(os.path.expanduser(value)) if value else None

    def validate(self, cfg, report):
        where = os.path.basename(cfg.platform_path)
        if not PROJECT_RE.match(cfg.get("COMPOSE_PROJECT_NAME") or ""):
            report.error(f"COMPOSE_PROJECT_NAME must be lowercase letters, digits, '-' or '_' ({where})")
        positive_int(cfg, report, "DEEPAGENTS_HOST_PORT", where)
        overlay = self._overlay_dir(cfg)
        if cfg.server_value("AGENTS_OVERLAY_MANIFEST") and not overlay:
            report.error(f"AGENTS_OVERLAY_MANIFEST is set: set OVERLAY_DIR in {where} to your overlay folder")
        if overlay and not os.path.isfile(os.path.join(overlay, "agents.yaml")):
            report.error(f"OVERLAY_DIR {overlay} has no agents.yaml")

    def preflight(self, cfg, report, ctx):
        if run(["docker", "info", "--format", "{{.ServerVersion}}"], check=False).returncode != 0:
            report.error("Docker is installed but the daemon is not reachable (is Docker running?)")
            return
        if run(["docker", "compose", "version"], check=False).returncode != 0:
            report.error("Docker Compose v2 ('docker compose') is required")
            return
        ok("Docker and Docker Compose are available")
        if cfg.get("REGISTRY_USERNAME"):
            if registry.check_image(cfg, report):
                ok(f"Image available: {cfg.image}")
        else:
            info(f"Pulling {cfg.image} with this host's Docker login ...")
            if run(["docker", "pull", "-q", cfg.image], check=False, timeout=1800).returncode == 0:
                ok(f"Image available: {cfg.image}")
            else:
                report.error(f"Cannot pull {cfg.image}. Set REGISTRY_USERNAME / REGISTRY_PASSWORD in platform.env "
                             f"or run 'docker login {cfg.get('REGISTRY_SERVER')}' first")
        if cfg.postgres_container:
            volume = f"{self._project(cfg)}_{PG_VOLUME}"
            exists = run(["docker", "volume", "inspect", volume], check=False).returncode == 0
            if exists and ctx.postgres_password_generated:
                report.error(f"Postgres volume '{volume}' already exists but DEEPAGENTS_POSTGRES_PASSWORD is empty. "
                             "Set it in platform.env to the password the volume was created with.")
            elif exists:
                info(f"Reusing existing Postgres data volume '{volume}'")

    def postgres_url(self, cfg):
        password = quote(cfg.get("DEEPAGENTS_POSTGRES_PASSWORD"), safe="")
        return f"postgresql://{PG_USER}:{password}@{PG}:5432/{PG_DB}"

    def redis_url(self, cfg):
        return f"redis://{REDIS}:6379/0"

    def fetch_existing_token(self, cfg):
        return envfile.load_optional(os.path.join(self.out_dir, "server.env")).get("A2A_BEARER_TOKENS")

    def fetch_existing_postgres_password(self, cfg):
        return envfile.load_optional(os.path.join(self.out_dir, "postgres.env")).get("POSTGRES_PASSWORD")

    def plan(self, cfg):
        extra = [n for n, used in (("Postgres", cfg.postgres_container), ("Redis", cfg.redis_container)) if used]
        return [f"Docker Compose project '{self._project(cfg)}' on this host"
                + (f" with {' and '.join(extra)} containers" if extra else "")]

    def compose_yaml(self, cfg):
        lines = [f"name: {_q(self._project(cfg))}", "services:"]
        depends = []
        if cfg.postgres_container:
            depends.append(PG)
            lines += [
                f"  {PG}:",
                f"    image: {_q(PG_IMAGE)}",
                "    restart: unless-stopped",
                "    env_file: [postgres.env]",
                "    volumes:",
                f"      - {PG_VOLUME}:/var/lib/postgresql/data",
                "    healthcheck:",
                f"      test: [\"CMD-SHELL\", {_q(f'pg_isready -U {PG_USER} -d {PG_DB}')}]",
                "      interval: 5s",
                "      timeout: 3s",
                "      retries: 10",
            ]
        if cfg.redis_container:
            depends.append(REDIS)
            lines += [
                f"  {REDIS}:",
                f"    image: {_q(REDIS_IMAGE)}",
                "    restart: unless-stopped",
                "    healthcheck:",
                '      test: ["CMD", "redis-cli", "ping"]',
                "      interval: 5s",
                "      timeout: 3s",
                "      retries: 10",
            ]
        bind = f"{cfg.get('DEEPAGENTS_HOST_BIND')}:{cfg.get('DEEPAGENTS_HOST_PORT')}:8000"
        lines += [
            f"  {SERVER}:",
            f"    image: {_q(cfg.image)}",
            "    restart: unless-stopped",
            "    env_file: [server.env]",
            "    ports:",
            f"      - {_q(bind)}",
            "    extra_hosts:",
            '      - "host.docker.internal:host-gateway"',
        ]
        overlay = self._overlay_dir(cfg)
        if overlay:
            lines += ["    volumes:", f"      - {_q(overlay + ':/config/overlay:ro')}"]
        if depends:
            lines += ["    depends_on:"]
            for name in depends:
                lines += [f"      {name}:", "        condition: service_healthy"]
        if cfg.postgres_container:
            lines += ["volumes:", f"  {PG_VOLUME}:"]
        return "\n".join(lines) + "\n"

    def deploy(self, cfg, env, ctx):
        write_private(os.path.join(self.out_dir, "docker-compose.yml"), self.compose_yaml(cfg))
        if cfg.postgres_container:
            write_private(os.path.join(self.out_dir, "postgres.env"),
                          f"POSTGRES_DB={PG_DB}\nPOSTGRES_USER={PG_USER}\n"
                          f"POSTGRES_PASSWORD={envfile.quote(cfg.get('DEEPAGENTS_POSTGRES_PASSWORD'))}\n")
        ok(f"Wrote {os.path.join(self.out_dir, 'docker-compose.yml')}")
        if cfg.get("REGISTRY_USERNAME"):
            run(["docker", "login", cfg.get("REGISTRY_SERVER"), "-u", cfg.get("REGISTRY_USERNAME"), "--password-stdin"],
                input_text=cfg.get("REGISTRY_PASSWORD"))
        run(self._compose(cfg, "config", "--quiet"))
        info("Pulling images ...")
        run_stream(self._compose(cfg, "pull"))
        info("Starting containers ...")
        try:
            run_stream(self._compose(cfg, "up", "-d"))
        except InstallerError as exc:
            warn(str(exc).splitlines()[-1])

    def _states(self, cfg):
        result = run(self._compose(cfg, "ps", "--all", "--format", "json"), check=False, log_output=False)
        text = (result.stdout or "").strip()
        if not text:
            return {}
        items = json.loads(text) if text.startswith("[") else [json.loads(l) for l in text.splitlines() if l.strip()]
        return {i.get("Service"): (i.get("State", ""), i.get("Health", "")) for i in items}

    def status(self, cfg, ctx):
        deadline = time.time() + 300
        while True:
            state, health = self._states(cfg).get(SERVER, ("missing", ""))
            if state == "running" and health in ("healthy", ""):
                break
            if state in ("exited", "dead", "restarting") or time.time() > deadline:
                return False, [("Server container", f"{state} ({health or 'no health'}) - "
                                f"docker compose -p {self._project(cfg)} logs {SERVER}")]
            time.sleep(5)
        url = f"http://{cfg.get('PUBLIC_HOSTNAME')}:{cfg.get('DEEPAGENTS_HOST_PORT')}"
        return True, [
            ("Server container", f"{state} ({health or 'started'})"),
            ("Server address", url),
            ("From a container on this host", f"http://host.docker.internal:{cfg.get('DEEPAGENTS_HOST_PORT')}"),
        ]
