"""Docker Compose (single host) deployment."""

import json
import os
import re
import time

from .. import registry
from ..config import normalize_sslmode, positive_int
from ..health import FAIL, PASS, Check, admin_login_check, http_check, oauth_check
from ..util import InstallerError, info, ok, run, run_stream, warn, write_private
from . import Platform

PG_IMAGE = "public.ecr.aws/docker/library/postgres:15-alpine"
ORCH, ADMIN, PG = "orchestrator", "admin-console-service", "orchestrator-postgres"
PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def _q(value):
    return json.dumps(str(value))


class ComposePlatform(Platform):
    key = "compose"
    label = "Docker Compose"
    tools = (("docker", "Install Docker Engine (Linux) or Docker Desktop (Windows / macOS)."),)
    supports_db_create = True

    def _project(self, cfg):
        return cfg.get("COMPOSE_PROJECT_NAME")

    def _compose_cmd(self, cfg, ctx, *args):
        return ["docker", "compose", "-p", self._project(cfg), "-f", os.path.join(ctx.out_dir, "docker-compose.yml"), *args]

    def _volume(self, cfg):
        return f"{self._project(cfg)}_postgres_data"

    def validate(self, cfg, report):
        where = os.path.basename(cfg.platform_path)
        if not PROJECT_RE.match(cfg.get("COMPOSE_PROJECT_NAME") or ""):
            report.error(f"COMPOSE_PROJECT_NAME must be lowercase letters, digits, '-' or '_' ({where})")
        keys = ["ORCHESTRATOR_HOST_PORT"]
        if cfg.admin_enabled:
            keys.append("ADMIN_CONSOLE_HOST_PORT")
        if cfg.flag("POSTGRES_CREATE"):
            keys.append("POSTGRES_HOST_PORT")
        for key in keys:
            positive_int(cfg, report, key, where)
        ports = [cfg.get(k) for k in keys]
        if len(set(ports)) != len(ports):
            report.error(f"{', '.join(keys)} must all be different ({where})")
        host = (cfg.get("POSTGRES_HOST") or "").lower()
        if not cfg.flag("POSTGRES_CREATE") and host in ("localhost", "127.0.0.1", "::1"):
            report.error(
                "POSTGRES_HOST=localhost points at the container itself. "
                "Use host.docker.internal for a database on this host, or its DNS name / IP."
            )

    def preflight(self, cfg, report, ctx):
        if run(["docker", "info", "--format", "{{.ServerVersion}}"], check=False).returncode != 0:
            report.error("Docker is installed but the daemon is not reachable (is Docker running? do you have permission?)")
            return
        if run(["docker", "compose", "version"], check=False).returncode != 0:
            report.error("Docker Compose v2 ('docker compose') is required")
            return
        ok("Docker and Docker Compose are available")

        if cfg.get("REGISTRY_USERNAME"):
            if registry.check_image(cfg, report):
                ok(f"Image available: {cfg.image}")
        else:
            # Without credentials in copilot.env, rely on this host's existing docker login.
            info(f"Pulling {cfg.image} with this host's Docker login ...")
            if run(["docker", "pull", "-q", cfg.image], check=False, timeout=1800).returncode == 0:
                ok(f"Image available: {cfg.image}")
            else:
                report.error(
                    f"Cannot pull image {cfg.image}. Set REGISTRY_USERNAME / REGISTRY_PASSWORD in copilot.env "
                    f"or run 'docker login {cfg.get('REGISTRY_SERVER')}' first"
                )

        if cfg.flag("POSTGRES_CREATE"):
            exists = run(["docker", "volume", "inspect", self._volume(cfg)], check=False).returncode == 0
            if exists and ctx.postgres_password_generated:
                report.error(
                    f"PostgreSQL volume '{self._volume(cfg)}' already exists, but no POSTGRES_PASSWORD was configured. "
                    "Set POSTGRES_PASSWORD in copilot.env to the password the database was created with."
                )
            elif exists:
                info(f"Reusing existing PostgreSQL data volume '{self._volume(cfg)}'")
        elif not ctx.options.skip_db_check:
            self._check_database(cfg, report)

    def _check_database(self, cfg, report):
        sslmode = normalize_sslmode(cfg.get("POSTGRES_SSLMODE"))
        if sslmode.startswith("verify"):
            sslmode = "require"
        conninfo = (
            f"host={cfg.get('POSTGRES_HOST')} port={cfg.get('POSTGRES_PORT')} dbname={cfg.get('POSTGRES_DB')} "
            f"user={cfg.get('POSTGRES_USER')} sslmode={sslmode} connect_timeout=10"
        )
        info(f"Checking PostgreSQL connectivity to {cfg.get('POSTGRES_HOST')}:{cfg.get('POSTGRES_PORT')} ...")
        result = run(
            ["docker", "run", "--rm", "-e", "PGPASSWORD", "--add-host", "host.docker.internal:host-gateway",
             PG_IMAGE, "psql", conninfo, "-tAc", "select 1"],
            env={"PGPASSWORD": cfg.get("POSTGRES_PASSWORD")},
            check=False,
            timeout=300,
        )
        if result.returncode == 0:
            ok("PostgreSQL connection and login succeeded")
            return
        detail = (result.stderr or result.stdout).strip().splitlines()
        report.error("PostgreSQL check failed: " + (detail[-1] if detail else "unknown error") +
                     " (use --skip-db-check to bypass)")

    def database_host(self, cfg):
        return PG if cfg.flag("POSTGRES_CREATE") else cfg.get("POSTGRES_HOST")

    def orchestrator_internal_url(self, cfg):
        return f"http://{ORCH}:8080"

    def default_cors(self, cfg):
        port = cfg.get("ADMIN_CONSOLE_HOST_PORT")
        origins = [f"http://{cfg.get('PUBLIC_HOSTNAME')}:{port}", f"http://localhost:{port}"]
        return ",".join(dict.fromkeys(origins))

    def plan(self, cfg):
        lines = [f"Docker Compose project '{self._project(cfg)}' on this host"]
        if cfg.flag("POSTGRES_CREATE"):
            lines.append(f"PostgreSQL container '{PG}' with volume '{self._volume(cfg)}'")
        return lines

    def compose_yaml(self, cfg, ctx):
        image = _q(cfg.image)
        lines = [f"name: {_q(self._project(cfg))}", "services:"]
        creating_pg = cfg.flag("POSTGRES_CREATE")
        if creating_pg:
            user, db = cfg.get("POSTGRES_USER"), cfg.get("POSTGRES_DB")
            lines += [
                f"  {PG}:",
                f"    image: {_q(PG_IMAGE)}",
                "    restart: unless-stopped",
                "    env_file: [postgres.env]",
                "    ports:",
                f"      - {_q('127.0.0.1:' + cfg.get('POSTGRES_HOST_PORT') + ':5432')}",
                "    volumes:",
                "      - postgres_data:/var/lib/postgresql/data",
                "    healthcheck:",
                f"      test: [\"CMD-SHELL\", {_q(f'pg_isready -U {user} -d {db}')}]",
                "      interval: 10s",
                "      timeout: 5s",
                "      retries: 10",
            ]
        lines += [
            f"  {ORCH}:",
            f"    image: {image}",
            "    restart: unless-stopped",
            "    env_file: [orchestrator.env]",
            "    ports:",
            f"      - {_q(cfg.get('ORCHESTRATOR_HOST_PORT') + ':8080')}",
            "    extra_hosts:",
            '      - "host.docker.internal:host-gateway"',
        ]
        if cfg.provider == "vertex_ai":
            source = os.path.abspath(os.path.expanduser(cfg.get("VERTEX_CREDENTIALS_FILE")))
            lines += ["    volumes:", f"      - {_q(source + ':/app/credentials/credentials.json:ro')}"]
        if creating_pg:
            lines += ["    depends_on:", f"      {PG}:", "        condition: service_healthy"]
        lines += [
            "    healthcheck:",
            '      test: ["CMD", "curl", "-fsS", "-o", "/dev/null", "http://localhost:8080/"]',
            "      interval: 30s",
            "      timeout: 10s",
            "      retries: 5",
            "      start_period: 60s",
        ]
        if cfg.admin_enabled:
            lines += [
                f"  {ADMIN}:",
                f"    image: {image}",
                "    restart: unless-stopped",
                '    command: ["python", "/app/admin_console/admin_main.py"]',
                "    env_file: [admin-console.env]",
                "    ports:",
                f"      - {_q(cfg.get('ADMIN_CONSOLE_HOST_PORT') + ':8081')}",
                "    extra_hosts:",
                '      - "host.docker.internal:host-gateway"',
                "    depends_on:",
                f"      {ORCH}:",
                "        condition: service_healthy",
                "    healthcheck:",
                '      test: ["CMD", "curl", "-fsS", "-o", "/dev/null", "http://localhost:8081/health"]',
                "      interval: 30s",
                "      timeout: 10s",
                "      retries: 5",
                "      start_period: 30s",
            ]
        if creating_pg:
            # Same volume name as the legacy scripts, so existing data is reused.
            lines += ["volumes:", "  postgres_data:", f"    name: {_q(self._volume(cfg))}"]
        return "\n".join(lines) + "\n"

    def deploy(self, cfg, rendered, ctx):
        compose_path = os.path.join(ctx.out_dir, "docker-compose.yml")
        write_private(compose_path, self.compose_yaml(cfg, ctx))
        if cfg.flag("POSTGRES_CREATE"):
            from ..envfile import quote

            write_private(
                os.path.join(ctx.out_dir, "postgres.env"),
                "".join(f"{k}={quote(cfg.get(k))}\n" for k in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD")),
            )
        ok(f"Wrote {compose_path}")

        if cfg.get("REGISTRY_USERNAME"):
            run(["docker", "login", cfg.get("REGISTRY_SERVER"), "-u", cfg.get("REGISTRY_USERNAME"), "--password-stdin"],
                input_text=cfg.get("REGISTRY_PASSWORD"))
            ok(f"Logged in to {cfg.get('REGISTRY_SERVER')}")
        run(self._compose_cmd(cfg, ctx, "config", "--quiet"))
        info("Pulling images ...")
        run_stream(self._compose_cmd(cfg, ctx, "pull"))
        info("Starting services ...")
        try:
            run_stream(self._compose_cmd(cfg, ctx, "up", "-d"))
        except InstallerError as exc:
            # 'up' fails when a dependency is unhealthy; verification reports the cause.
            warn(str(exc).splitlines()[-1])

    def _service_states(self, cfg, ctx):
        result = run(self._compose_cmd(cfg, ctx, "ps", "--all", "--format", "json"), check=False, log_output=False)
        text = (result.stdout or "").strip()
        if not text:
            return {}
        items = json.loads(text) if text.startswith("[") else [json.loads(l) for l in text.splitlines() if l.strip()]
        return {item.get("Service"): (item.get("State", ""), item.get("Health", "")) for item in items}

    def _wait_healthy(self, cfg, ctx, timeout=420):
        services = [ORCH] + ([ADMIN] if cfg.admin_enabled else [])
        deadline = time.time() + timeout
        while True:
            states = self._service_states(cfg, ctx)
            pending = [s for s in services if states.get(s, ("", ""))[1] != "healthy"]
            failed = [s for s in services if states.get(s, ("", ""))[0] in ("exited", "dead", "restarting")]
            if not pending:
                return {}
            if failed or time.time() > deadline:
                return {s: states.get(s, ("missing", "")) for s in pending}
            time.sleep(5)

    def verify(self, cfg, rendered, ctx):
        checks = []
        info("Waiting for containers to report healthy ...")
        unhealthy = self._wait_healthy(cfg, ctx)
        if unhealthy:
            for service, (state, health) in unhealthy.items():
                logs = run(self._compose_cmd(cfg, ctx, "logs", "--no-color", "--tail", "200", service), check=False)
                tail = [l.split("|", 1)[-1].strip() for l in (logs.stdout or "").splitlines() if l.strip()][-3:]
                checks.append(Check(f"Container {service}", FAIL, f"state={state} health={health or 'n/a'}; "
                                    f"last log lines: {' / '.join(tail) or 'none'}; full logs: "
                                    f"docker compose -p {self._project(cfg)} logs {service}"))
            return checks
        else:
            checks.append(Check("Containers healthy", PASS, "all services report healthy"))

        orch_url = f"http://127.0.0.1:{cfg.get('ORCHESTRATOR_HOST_PORT')}"
        checks.append(http_check("Orchestrator API", orch_url + "/", timeout=60))
        if cfg.admin_enabled:
            admin_url = f"http://127.0.0.1:{cfg.get('ADMIN_CONSOLE_HOST_PORT')}"
            checks.append(http_check("Admin Console", admin_url + "/health", timeout=60))
            result = run(self._compose_cmd(cfg, ctx, "exec", "-T", ADMIN, "curl", "-fsS", "-o", "/dev/null",
                                           f"http://{ORCH}:8080/"), check=False, timeout=60)
            checks.append(Check("Admin Console -> Orchestrator", PASS if result.returncode == 0 else FAIL,
                                "internal URL http://orchestrator:8080 reachable" if result.returncode == 0
                                else "Admin Console container cannot reach the Orchestrator"))
            checks.append(admin_login_check(admin_url, ctx.plaintext.get("ADMIN_PASSWORD")))
        checks.append(oauth_check(orch_url, ctx.plaintext.get("OAUTH2_CLIENT_ID"), ctx.plaintext.get("OAUTH2_CLIENT_SECRET")))
        return checks

    def urls(self, cfg):
        host = cfg.get("PUBLIC_HOSTNAME")
        urls = [("Orchestrator", f"http://{host}:{cfg.get('ORCHESTRATOR_HOST_PORT')}")]
        if cfg.admin_enabled:
            urls.append(("Admin Console", f"http://{host}:{cfg.get('ADMIN_CONSOLE_HOST_PORT')}"))
        return urls
