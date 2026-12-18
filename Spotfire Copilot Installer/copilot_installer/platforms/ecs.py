"""AWS ECS / Fargate deployment (existing cluster, subnets and security groups)."""

import json
import os
import time

from .. import registry
from ..health import FAIL, PASS, SKIP, Check, admin_login_check, http_check, oauth_check, tcp_reachable
from ..util import info, ok, run, secret_tempfile, write_private
from . import Platform

CRED_KEYS = ("SECRET_KEY", "HASHED_ADMIN_PASSWORD", "OAUTH2_CLIENT_ID", "OAUTH2_CLIENT_SECRET_HASH")
ADMIN_CRED_KEYS = ("SECRET_KEY",)


def _csv(value):
    return [item.strip() for item in (value or "").split(",") if item.strip()]


class EcsPlatform(Platform):
    key = "ecs"
    label = "AWS ECS / Fargate"
    tools = (("aws", "Install AWS CLI v2 and configure credentials (aws configure / aws sso login)."),)

    def __init__(self):
        self.account = None

    # --- helpers ------------------------------------------------------------
    def _aws(self, cfg, *args):
        cmd = ["aws", *args, "--region", cfg.get("AWS_REGION"), "--output", "json"]
        if cfg.get("AWS_PROFILE"):
            cmd += ["--profile", cfg.get("AWS_PROFILE")]
        return cmd

    def _json(self, cfg, *args, check=True, log_output=True):
        result = run(self._aws(cfg, *args), check=check, log_output=log_output)
        if result.returncode != 0:
            return None
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def _prefix(self, cfg):
        return cfg.get("ECS_SERVICE_PREFIX")

    def _service(self, cfg, component):
        return f"{self._prefix(cfg)}-{component}"

    def _secret_name(self, cfg, component):
        return f"{cfg.get('ECS_SECRETS_PREFIX')}/{component}"

    # --- validation ---------------------------------------------------------
    def validate(self, cfg, report):
        where = os.path.basename(cfg.platform_path)
        app = os.path.basename(cfg.app_path)
        for key in ("AWS_REGION", "ECS_CLUSTER", "ECS_SERVICE_PREFIX", "ECS_SUBNETS", "ECS_SECURITY_GROUPS",
                    "ECS_SECRETS_PREFIX"):
            report.require(cfg, key, where)
        for key in ("REGISTRY_USERNAME", "REGISTRY_PASSWORD"):
            report.require(cfg, key, app, "ECS pulls the images with these credentials")
        from ..config import positive_int

        for key in ("ECS_TASK_CPU", "ECS_TASK_MEMORY", "ECS_DESIRED_COUNT"):
            positive_int(cfg, report, key, where)
        if (cfg.get("ECS_ASSIGN_PUBLIC_IP") or "").upper() not in ("ENABLED", "DISABLED"):
            report.error(f"ECS_ASSIGN_PUBLIC_IP must be ENABLED or DISABLED ({where})")
        if cfg.admin_enabled and not (cfg.get("ECS_SERVICE_CONNECT_NAMESPACE") or cfg.get("ECS_ORCHESTRATOR_INTERNAL_URL")):
            report.error(f"ECS_SERVICE_CONNECT_NAMESPACE (or ECS_ORCHESTRATOR_INTERNAL_URL) is required in {where} "
                         "so the Admin Console can reach the Orchestrator")
        if cfg.provider == "vertex_ai":
            report.error("LLM_PROVIDER=vertex_ai needs a service-account key file and is not supported on ECS by this "
                         "installer; use gemini, or deploy with Docker Compose / Kubernetes")
        if cfg.provider == "aws_bedrock" and not cfg.get("AWS_ACCESS_KEY_ID") and not cfg.get("ECS_TASK_ROLE_ARN"):
            report.error(f"ECS_TASK_ROLE_ARN is required in {where} for Bedrock without access keys "
                         "(the task role needs bedrock:InvokeModel*)")
        if cfg.credentials_source == "external" and not (cfg.get("EXTERNAL_CREDENTIALS_REF") or "").startswith("arn:aws:secretsmanager:"):
            report.error(f"EXTERNAL_CREDENTIALS_REF must be an AWS Secrets Manager ARN ({app})")

    def preflight(self, cfg, report, ctx):
        ident = self._json(cfg, "sts", "get-caller-identity", check=False)
        if not ident:
            report.error("AWS CLI is not authenticated (aws sts get-caller-identity failed). Run 'aws configure' or 'aws sso login'"
                         + (f" for profile {cfg.get('AWS_PROFILE')}" if cfg.get("AWS_PROFILE") else ""))
            return
        self.account = ident["Account"]
        ok(f"AWS account {self.account} ({ident.get('Arn')})")

        clusters = self._json(cfg, "ecs", "describe-clusters", "--clusters", cfg.get("ECS_CLUSTER"), check=False) or {}
        active = [c for c in clusters.get("clusters", []) if c.get("status") == "ACTIVE"]
        if active:
            ok(f"ECS cluster {cfg.get('ECS_CLUSTER')} is active")
        else:
            report.error(f"ECS cluster '{cfg.get('ECS_CLUSTER')}' not found or not ACTIVE in {cfg.get('AWS_REGION')}")

        subnets = _csv(cfg.get("ECS_SUBNETS"))
        if self._json(cfg, "ec2", "describe-subnets", "--subnet-ids", *subnets, check=False) is None:
            report.error(f"One or more subnets not found: {', '.join(subnets)}")
        groups = _csv(cfg.get("ECS_SECURITY_GROUPS"))
        if self._json(cfg, "ec2", "describe-security-groups", "--group-ids", *groups, check=False) is None:
            report.error(f"One or more security groups not found: {', '.join(groups)}")

        namespace = cfg.get("ECS_SERVICE_CONNECT_NAMESPACE")
        if namespace:
            found = self._json(cfg, "servicediscovery", "list-namespaces", check=False) or {}
            names = {n.get("Name") for n in found.get("Namespaces", [])} | {n.get("Arn") for n in found.get("Namespaces", [])}
            if namespace not in names:
                report.error(f"Cloud Map namespace '{namespace}' not found (ECS_SERVICE_CONNECT_NAMESPACE)")

        if registry.check_image(cfg, report):
            ok(f"Image available: {cfg.image}")

        if cfg.credentials_source == "external":
            if self._json(cfg, "secretsmanager", "describe-secret", "--secret-id", cfg.get("EXTERNAL_CREDENTIALS_REF"), check=False) is None:
                report.error(f"Secret {cfg.get('EXTERNAL_CREDENTIALS_REF')} not found or not accessible")

        if not ctx.options.skip_db_check:
            reachable, detail = tcp_reachable(cfg.get("POSTGRES_HOST"), cfg.get("POSTGRES_PORT"))
            if reachable:
                ok("PostgreSQL port reachable from this machine")
            else:
                report.warn(f"PostgreSQL {cfg.get('POSTGRES_HOST')}:{cfg.get('POSTGRES_PORT')} is not reachable from this "
                            f"machine ({detail}). Expected for private databases; the ECS tasks must be able to reach it.")

    # --- rendering ----------------------------------------------------------
    def orchestrator_internal_url(self, cfg):
        if cfg.get("ECS_SERVICE_CONNECT_NAMESPACE"):
            return "http://orchestrator:8080"
        return cfg.get("ECS_ORCHESTRATOR_INTERNAL_URL")

    def default_cors(self, cfg):
        return cfg.get("ADMIN_CONSOLE_PUBLIC_URL")

    def fetch_existing_credentials(self, cfg):
        data = self._json(cfg, "secretsmanager", "get-secret-value", "--secret-id",
                          self._secret_name(cfg, "orchestrator"), check=False, log_output=False)
        if not data:
            return {}
        values = json.loads(data.get("SecretString") or "{}")
        return {k: values[k] for k in CRED_KEYS if values.get(k)}

    def plan(self, cfg):
        services = [self._service(cfg, "orchestrator")] + ([self._service(cfg, "admin-console")] if cfg.admin_enabled else [])
        return [f"ECS services {', '.join(services)} in cluster {cfg.get('ECS_CLUSTER')} ({cfg.get('AWS_REGION')})",
                f"AWS Secrets Manager secrets under {cfg.get('ECS_SECRETS_PREFIX')}/"]

    # --- deployment ---------------------------------------------------------
    def _ensure_exec_role(self, cfg, secret_arns):
        if cfg.get("ECS_EXECUTION_ROLE_ARN"):
            return cfg.get("ECS_EXECUTION_ROLE_ARN")
        name = f"{self._prefix(cfg)}-ecs-exec-role"
        role = self._json(cfg, "iam", "get-role", "--role-name", name, check=False)
        if role is None:
            trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "sts:AssumeRole",
                                                              "Principal": {"Service": "ecs-tasks.amazonaws.com"}}]}
            role = self._json(cfg, "iam", "create-role", "--role-name", name, "--assume-role-policy-document", json.dumps(trust))
            run(self._aws(cfg, "iam", "attach-role-policy", "--role-name", name, "--policy-arn",
                          "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"))
            ok(f"Created execution role {name}")
            created = True
        else:
            created = False
        policy = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": ["secretsmanager:GetSecretValue"],
                                                           "Resource": sorted(set(secret_arns))}]}
        run(self._aws(cfg, "iam", "put-role-policy", "--role-name", name, "--policy-name", "SpotfireCopilotSecretsRead",
                      "--policy-document", json.dumps(policy)))
        if created:
            info("Waiting for the new IAM role to propagate ...")
            time.sleep(15)
        return role["Role"]["Arn"]

    def _put_secret(self, cfg, name, payload):
        existing = self._json(cfg, "secretsmanager", "describe-secret", "--secret-id", name, check=False)
        with secret_tempfile(json.dumps(payload)) as path:
            uri = "file://" + path.replace("\\", "/")
            if existing:
                run(self._aws(cfg, "secretsmanager", "put-secret-value", "--secret-id", name, "--secret-string", uri))
                arn = existing["ARN"]
            else:
                created = self._json(cfg, "secretsmanager", "create-secret", "--name", name, "--secret-string", uri,
                                     "--description", "Spotfire Copilot (managed by the installer)")
                arn = created["ARN"]
        ok(f"Secret {name} stored in AWS Secrets Manager")
        return arn

    def _container(self, cfg, name, port, health_path, env, secrets, arn_for, command=None):
        container = {
            "name": name,
            "image": cfg.image,
            "essential": True,
            "portMappings": [{"containerPort": port, "protocol": "tcp", "name": name}],
            "repositoryCredentials": {"credentialsParameter": arn_for["registry"]},
            "environment": [{"name": k, "value": str(v)} for k, v in env.items()],
            "secrets": [{"name": k, "valueFrom": f"{arn_for[k]}:{k}::"} for k in secrets],
            "logConfiguration": {"logDriver": "awslogs", "options": {
                "awslogs-group": f"/ecs/{self._prefix(cfg)}",
                "awslogs-region": cfg.get("AWS_REGION"),
                "awslogs-stream-prefix": name,
            }},
            "healthCheck": {"command": ["CMD-SHELL", f"curl -fsS -o /dev/null http://localhost:{port}{health_path} || exit 1"],
                            "interval": 30, "timeout": 10, "retries": 5, "startPeriod": 120},
        }
        if command:
            container["command"] = command
        return container

    def _task_definition(self, cfg, name, container, exec_role):
        task = {
            "family": self._service(cfg, name),
            "networkMode": "awsvpc",
            "requiresCompatibilities": ["FARGATE"],
            "cpu": str(cfg.get("ECS_TASK_CPU")),
            "memory": str(cfg.get("ECS_TASK_MEMORY")),
            "executionRoleArn": exec_role,
            "containerDefinitions": [container],
        }
        if cfg.get("ECS_TASK_ROLE_ARN"):
            task["taskRoleArn"] = cfg.get("ECS_TASK_ROLE_ARN")
        return task

    def _register(self, cfg, ctx, name, task):
        path = os.path.join(ctx.out_dir, f"ecs-task-{name}.json")
        write_private(path, json.dumps(task, indent=2) + "\n")
        result = self._json(cfg, "ecs", "register-task-definition", "--cli-input-json", "file://" + path.replace("\\", "/"))
        arn = result["taskDefinition"]["taskDefinitionArn"]
        ok(f"Registered task definition {arn.split('/')[-1]}")
        return arn

    def _upsert_service(self, cfg, component, task_arn, port, target_group, connect):
        service = self._service(cfg, component)
        described = self._json(cfg, "ecs", "describe-services", "--cluster", cfg.get("ECS_CLUSTER"), "--services", service)
        exists = any(s.get("status") == "ACTIVE" for s in described.get("services", []))
        extra = []
        if connect:
            extra += ["--service-connect-configuration", json.dumps(connect)]
        if target_group:
            extra += ["--load-balancers", json.dumps([{"targetGroupArn": target_group, "containerName": component,
                                                       "containerPort": port}]),
                      "--health-check-grace-period-seconds", "180"]
        if exists:
            run(self._aws(cfg, "ecs", "update-service", "--cluster", cfg.get("ECS_CLUSTER"), "--service", service,
                          "--task-definition", task_arn, "--desired-count", str(cfg.get("ECS_DESIRED_COUNT")),
                          "--force-new-deployment", *extra))
            ok(f"Updated ECS service {service}")
        else:
            network = {"awsvpcConfiguration": {"subnets": _csv(cfg.get("ECS_SUBNETS")),
                                               "securityGroups": _csv(cfg.get("ECS_SECURITY_GROUPS")),
                                               "assignPublicIp": cfg.get("ECS_ASSIGN_PUBLIC_IP").upper()}}
            run(self._aws(cfg, "ecs", "create-service", "--cluster", cfg.get("ECS_CLUSTER"), "--service-name", service,
                          "--task-definition", task_arn, "--desired-count", str(cfg.get("ECS_DESIRED_COUNT")),
                          "--launch-type", "FARGATE", "--network-configuration", json.dumps(network), *extra))
            ok(f"Created ECS service {service}")
        return service

    def deploy(self, cfg, rendered, ctx):
        if not self.account:
            self.account = self._json(cfg, "sts", "get-caller-identity")["Account"]
        checksum = rendered.checksum()
        arns = {"registry": self._put_secret(cfg, self._secret_name(cfg, "registry"),
                                             {"username": cfg.get("REGISTRY_USERNAME"), "password": cfg.get("REGISTRY_PASSWORD")})}
        orch_arn = self._put_secret(cfg, self._secret_name(cfg, "orchestrator"), rendered.orch_secrets)
        admin_arn = None
        if cfg.admin_enabled:
            admin_arn = self._put_secret(cfg, self._secret_name(cfg, "admin-console"), rendered.admin_secrets)
        all_arns = [arns["registry"], orch_arn] + ([admin_arn] if admin_arn else [])
        if rendered.external_credentials:
            all_arns.append(cfg.get("EXTERNAL_CREDENTIALS_REF"))
        exec_role = self._ensure_exec_role(cfg, all_arns)

        log_group = f"/ecs/{self._prefix(cfg)}"
        groups = self._json(cfg, "logs", "describe-log-groups", "--log-group-name-prefix", log_group) or {}
        if not any(g.get("logGroupName") == log_group for g in groups.get("logGroups", [])):
            run(self._aws(cfg, "logs", "create-log-group", "--log-group-name", log_group))
            ok(f"Created CloudWatch log group {log_group}")

        def secret_map(secret_names, own_arn, cred_keys):
            mapping = dict(arns)
            for key in secret_names:
                mapping[key] = own_arn
            if rendered.external_credentials:
                for key in cred_keys:
                    mapping[key] = cfg.get("EXTERNAL_CREDENTIALS_REF")
            return mapping

        orch_secret_keys = list(rendered.orch_secrets) + (list(CRED_KEYS) if rendered.external_credentials else [])
        orch_container = self._container(
            cfg, "orchestrator", 8080, "/", {**rendered.orch_config, "COPILOT_CONFIG_CHECKSUM": checksum},
            orch_secret_keys, secret_map(rendered.orch_secrets, orch_arn, CRED_KEYS))
        orch_task = self._register(cfg, ctx, "orchestrator", self._task_definition(cfg, "orchestrator", orch_container, exec_role))

        namespace = cfg.get("ECS_SERVICE_CONNECT_NAMESPACE")
        orch_connect = None
        if namespace:
            orch_connect = {"enabled": True, "namespace": namespace, "services": [{
                "portName": "orchestrator", "discoveryName": "orchestrator",
                "clientAliases": [{"port": 8080, "dnsName": "orchestrator"}]}]}
        self._upsert_service(cfg, "orchestrator", orch_task, 8080, cfg.get("ECS_ORCHESTRATOR_TARGET_GROUP_ARN"), orch_connect)

        if cfg.admin_enabled:
            admin_secret_keys = list(rendered.admin_secrets) + (list(ADMIN_CRED_KEYS) if rendered.external_credentials else [])
            admin_container = self._container(
                cfg, "admin-console", 8081, "/health", {**rendered.admin_config, "COPILOT_CONFIG_CHECKSUM": checksum},
                admin_secret_keys, secret_map(rendered.admin_secrets, admin_arn, ADMIN_CRED_KEYS),
                command=["python", "/app/admin_console/admin_main.py"])
            admin_task = self._register(cfg, ctx, "admin-console",
                                        self._task_definition(cfg, "admin-console", admin_container, exec_role))
            admin_connect = {"enabled": True, "namespace": namespace} if namespace else None
            self._upsert_service(cfg, "admin-console", admin_task, 8081,
                                 cfg.get("ECS_ADMIN_CONSOLE_TARGET_GROUP_ARN"), admin_connect)

    # --- verification -------------------------------------------------------
    def _service_check(self, cfg, component):
        service = self._service(cfg, component)
        info(f"Waiting for {service} to become stable (up to 15 minutes) ...")
        deadline = time.time() + 900
        while True:
            described = self._json(cfg, "ecs", "describe-services", "--cluster", cfg.get("ECS_CLUSTER"),
                                   "--services", service, log_output=False)
            svc = (described.get("services") or [{}])[0]
            primary = next((d for d in svc.get("deployments", []) if d.get("status") == "PRIMARY"), {})
            rollout = primary.get("rolloutState")
            if rollout == "COMPLETED" and svc.get("runningCount", 0) >= svc.get("desiredCount", 1):
                return Check(f"ECS service {service}", PASS, f"{svc['runningCount']}/{svc['desiredCount']} tasks running and healthy")
            if rollout == "FAILED" or time.time() > deadline:
                events = [e.get("message", "") for e in svc.get("events", [])[:3]]
                return Check(f"ECS service {service}", FAIL,
                             f"rollout {rollout or 'unknown'}; recent events: {' / '.join(events) or 'none'}; "
                             f"logs: CloudWatch /ecs/{self._prefix(cfg)}")
            time.sleep(15)

    def verify(self, cfg, rendered, ctx):
        checks = [self._service_check(cfg, "orchestrator")]
        if cfg.admin_enabled:
            checks.append(self._service_check(cfg, "admin-console"))
        if any(c.status == FAIL for c in checks):
            return checks
        orch_url = cfg.get("ORCHESTRATOR_PUBLIC_URL")
        if orch_url:
            checks.append(http_check("Orchestrator API", orch_url.rstrip("/") + "/", timeout=180))
            if rendered.external_credentials:
                checks.append(Check("OAuth2 client token", SKIP, "credentials are managed externally"))
            else:
                checks.append(oauth_check(orch_url, ctx.plaintext.get("OAUTH2_CLIENT_ID"), ctx.plaintext.get("OAUTH2_CLIENT_SECRET")))
        else:
            checks.append(Check("Orchestrator API", SKIP, "set ORCHESTRATOR_PUBLIC_URL to test it from this machine"))
        if cfg.admin_enabled:
            admin_url = cfg.get("ADMIN_CONSOLE_PUBLIC_URL")
            if admin_url:
                checks.append(http_check("Admin Console", admin_url.rstrip("/") + "/health", timeout=180))
                if not rendered.external_credentials:
                    checks.append(admin_login_check(admin_url, ctx.plaintext.get("ADMIN_PASSWORD")))
            else:
                checks.append(Check("Admin Console", SKIP, "set ADMIN_CONSOLE_PUBLIC_URL to test it from this machine"))
            checks.append(Check("Admin Console -> Orchestrator", SKIP,
                                f"tasks use {rendered.admin_config['ORCHESTRATOR_INTERNAL_URL']}; check the Admin Console "
                                "dashboard after signing in"))
        return checks

    def urls(self, cfg):
        urls = [("Orchestrator", cfg.get("ORCHESTRATOR_PUBLIC_URL") or "(no public URL - attach an ALB target group)")]
        if cfg.admin_enabled:
            urls.append(("Admin Console", cfg.get("ADMIN_CONSOLE_PUBLIC_URL") or "(no public URL - attach an ALB target group)"))
        return urls
