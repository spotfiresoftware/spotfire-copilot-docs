"""AWS ECS / Fargate. Postgres and Redis run as extra containers in the server task."""

import json
import os
import time
from urllib.parse import quote

from .. import registry
from ..config import PG_DB, PG_IMAGE, PG_USER, REDIS_IMAGE, is_secret, positive_int
from ..util import info, ok, run, secret_tempfile, write_private
from . import Platform

PGDATA = "/var/lib/postgresql/data/pgdata"


def _csv(value):
    return [item.strip() for item in (value or "").split(",") if item.strip()]


class EcsPlatform(Platform):
    key = "ecs"
    label = "AWS ECS / Fargate"
    tools = (("aws", "Install AWS CLI v2 and configure credentials (aws configure / aws sso login)."),)

    def _aws(self, cfg, *args):
        cmd = ["aws", *args, "--region", cfg.get("AWS_REGION"), "--output", "json"]
        return cmd + (["--profile", cfg.get("AWS_PROFILE")] if cfg.get("AWS_PROFILE") else [])

    def _json(self, cfg, *args, check=True, log_output=True):
        result = run(self._aws(cfg, *args), check=check, log_output=log_output)
        if result.returncode != 0:
            return None
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def _service(self, cfg):
        return cfg.get("ECS_SERVICE_NAME")

    def _secret_name(self, cfg, part):
        return f"{cfg.get('ECS_SECRETS_PREFIX')}/{part}"

    def _sidecars(self, cfg):
        return cfg.postgres_container or cfg.redis_container

    def validate(self, cfg, report):
        where = os.path.basename(cfg.platform_path)
        for key in ("AWS_REGION", "ECS_CLUSTER", "ECS_SERVICE_NAME", "ECS_SUBNETS", "ECS_SECURITY_GROUPS",
                    "REGISTRY_USERNAME", "REGISTRY_PASSWORD"):
            if not cfg.get(key):
                report.error(f"{key} is required in {where}")
        for key in ("ECS_TASK_CPU", "ECS_TASK_MEMORY", "ECS_DESIRED_COUNT"):
            positive_int(cfg, report, key, where)
        if (cfg.get("ECS_ASSIGN_PUBLIC_IP") or "").upper() not in ("ENABLED", "DISABLED"):
            report.error(f"ECS_ASSIGN_PUBLIC_IP must be ENABLED or DISABLED ({where})")
        if self._sidecars(cfg) and str(cfg.get("ECS_DESIRED_COUNT")) != "1":
            report.error("ECS_DESIRED_COUNT must be 1 while Postgres / Redis run in the task; set POSTGRES_URL and "
                         "REDIS_URL in deepagents.env to scale out")
        if bool(cfg.get("ECS_EFS_FILE_SYSTEM_ID")) != bool(cfg.get("ECS_EFS_ACCESS_POINT_ID")):
            report.error(f"Set both ECS_EFS_FILE_SYSTEM_ID and ECS_EFS_ACCESS_POINT_ID, or neither ({where})")
        if cfg.postgres_container and not cfg.get("ECS_EFS_FILE_SYSTEM_ID"):
            report.warn("Postgres runs without EFS storage: conversation history is lost when the task is replaced")
        if cfg.model_provider.startswith("bedrock") and not cfg.server_value("AWS_ACCESS_KEY_ID") \
                and not cfg.get("ECS_TASK_ROLE_ARN"):
            report.error(f"ECS_TASK_ROLE_ARN is required in {where} for Bedrock without access keys")
        if cfg.server_value("AGENTS_OVERLAY_MANIFEST"):
            report.error("Overlays are not supported on ECS by this installer; use Docker Compose or Kubernetes")
        if not (cfg.get("ECS_SERVICE_CONNECT_NAMESPACE") or cfg.get("ECS_TARGET_GROUP_ARN")):
            report.warn("Neither ECS_SERVICE_CONNECT_NAMESPACE nor ECS_TARGET_GROUP_ARN is set: the task's private IP "
                        "changes on every restart, so the Orchestrator registration would break")

    def preflight(self, cfg, report, ctx):
        ident = self._json(cfg, "sts", "get-caller-identity", check=False)
        if not ident:
            report.error("AWS CLI is not authenticated (aws sts get-caller-identity failed)")
            return
        ok(f"AWS account {ident['Account']}")
        clusters = self._json(cfg, "ecs", "describe-clusters", "--clusters", cfg.get("ECS_CLUSTER"), check=False) or {}
        if not any(c.get("status") == "ACTIVE" for c in clusters.get("clusters", [])):
            report.error(f"ECS cluster '{cfg.get('ECS_CLUSTER')}' not found or not ACTIVE")
        if self._json(cfg, "ec2", "describe-subnets", "--subnet-ids", *_csv(cfg.get("ECS_SUBNETS")), check=False) is None:
            report.error("One or more ECS_SUBNETS not found")
        if self._json(cfg, "ec2", "describe-security-groups", "--group-ids", *_csv(cfg.get("ECS_SECURITY_GROUPS")),
                      check=False) is None:
            report.error("One or more ECS_SECURITY_GROUPS not found")
        if registry.check_image(cfg, report):
            ok(f"Image available: {cfg.image}")

    def postgres_url(self, cfg):
        return f"postgresql://{PG_USER}:{quote(cfg.get('DEEPAGENTS_POSTGRES_PASSWORD'), safe='')}@localhost:5432/{PG_DB}"

    def redis_url(self, cfg):
        return "redis://localhost:6379/0"

    def _read_secret_json(self, cfg):
        data = self._json(cfg, "secretsmanager", "get-secret-value", "--secret-id", self._secret_name(cfg, "server"),
                          check=False, log_output=False)
        return json.loads((data or {}).get("SecretString") or "{}")

    def fetch_existing_token(self, cfg):
        return self._read_secret_json(cfg).get("A2A_BEARER_TOKENS")

    def fetch_existing_postgres_password(self, cfg):
        return self._read_secret_json(cfg).get("POSTGRES_PASSWORD")

    def plan(self, cfg):
        sidecars = [n for n, used in (("Postgres", cfg.postgres_container), ("Redis", cfg.redis_container)) if used]
        return [f"ECS service {self._service(cfg)} in cluster {cfg.get('ECS_CLUSTER')} ({cfg.get('AWS_REGION')})"
                + (f" with {' and '.join(sidecars)} in the same task" if sidecars else ""),
                f"AWS Secrets Manager secrets under {cfg.get('ECS_SECRETS_PREFIX')}/"]

    def _put_secret(self, cfg, name, payload):
        existing = self._json(cfg, "secretsmanager", "describe-secret", "--secret-id", name, check=False)
        with secret_tempfile(json.dumps(payload)) as path:
            uri = "file://" + path.replace("\\", "/")
            if existing:
                run(self._aws(cfg, "secretsmanager", "put-secret-value", "--secret-id", name, "--secret-string", uri))
                arn = existing["ARN"]
            else:
                arn = self._json(cfg, "secretsmanager", "create-secret", "--name", name, "--secret-string", uri,
                                 "--description", "Spotfire Copilot DeepAgents (managed by the installer)")["ARN"]
        ok(f"Secret {name} stored in AWS Secrets Manager")
        return arn

    def _exec_role(self, cfg, account, secret_arns):
        if cfg.get("ECS_EXECUTION_ROLE_ARN"):
            return cfg.get("ECS_EXECUTION_ROLE_ARN")
        name = f"{self._service(cfg)}-ecs-exec-role"
        role = self._json(cfg, "iam", "get-role", "--role-name", name, check=False)
        created = role is None
        if created:
            trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "sts:AssumeRole",
                                                              "Principal": {"Service": "ecs-tasks.amazonaws.com"}}]}
            role = self._json(cfg, "iam", "create-role", "--role-name", name, "--assume-role-policy-document", json.dumps(trust))
            run(self._aws(cfg, "iam", "attach-role-policy", "--role-name", name, "--policy-arn",
                          "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"))
            ok(f"Created execution role {name}")
        policy = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": ["secretsmanager:GetSecretValue"],
                                                           "Resource": sorted(set(secret_arns))}]}
        run(self._aws(cfg, "iam", "put-role-policy", "--role-name", name, "--policy-name", "DeepAgentsSecretsRead",
                      "--policy-document", json.dumps(policy)))
        if created:
            info("Waiting for the new IAM role to propagate ...")
            time.sleep(15)
        return role["Role"]["Arn"]

    def _logs(self, cfg, stream):
        return {"logDriver": "awslogs", "options": {"awslogs-group": f"/ecs/{self._service(cfg)}",
                                                    "awslogs-region": cfg.get("AWS_REGION"),
                                                    "awslogs-stream-prefix": stream}}

    def task_definition(self, cfg, env, server_arn, registry_arn, exec_role, checksum):
        config = {k: v for k, v in env.items() if not is_secret(k)}
        secret_keys = [k for k in env if is_secret(k)]
        server = {
            "name": "deepagents",
            "image": cfg.image,
            "essential": True,
            "portMappings": [{"containerPort": 8000, "protocol": "tcp", "name": "deepagents"}],
            "repositoryCredentials": {"credentialsParameter": registry_arn},
            "environment": [{"name": k, "value": str(v)} for k, v in config.items()]
                           + [{"name": "COPILOT_CONFIG_CHECKSUM", "value": checksum}],
            "secrets": [{"name": k, "valueFrom": f"{server_arn}:{k}::"} for k in secret_keys],
            "logConfiguration": self._logs(cfg, "deepagents"),
            "healthCheck": {"command": ["CMD-SHELL", "curl -fsS -o /dev/null http://localhost:8000/healthz || exit 1"],
                            "interval": 30, "timeout": 5, "retries": 3, "startPeriod": 60},
            "dependsOn": [],
        }
        containers = [server]
        volumes = []
        if cfg.postgres_container:
            postgres = {
                "name": "postgres",
                "image": PG_IMAGE,
                "essential": True,
                "environment": [{"name": "POSTGRES_DB", "value": PG_DB}, {"name": "POSTGRES_USER", "value": PG_USER},
                                {"name": "PGDATA", "value": PGDATA}],
                "secrets": [{"name": "POSTGRES_PASSWORD", "valueFrom": f"{server_arn}:POSTGRES_PASSWORD::"}],
                "healthCheck": {"command": ["CMD-SHELL", f"pg_isready -U {PG_USER} -d {PG_DB}"],
                                "interval": 10, "timeout": 5, "retries": 10, "startPeriod": 30},
                "logConfiguration": self._logs(cfg, "postgres"),
            }
            if cfg.get("ECS_EFS_FILE_SYSTEM_ID"):
                volumes.append({"name": "pgdata", "efsVolumeConfiguration": {
                    "fileSystemId": cfg.get("ECS_EFS_FILE_SYSTEM_ID"), "transitEncryption": "ENABLED",
                    "authorizationConfig": {"accessPointId": cfg.get("ECS_EFS_ACCESS_POINT_ID"), "iam": "DISABLED"}}})
                postgres["mountPoints"] = [{"sourceVolume": "pgdata", "containerPath": "/var/lib/postgresql/data"}]
            containers.append(postgres)
            server["dependsOn"].append({"containerName": "postgres", "condition": "HEALTHY"})
        if cfg.redis_container:
            containers.append({
                "name": "redis",
                "image": REDIS_IMAGE,
                "essential": True,
                "healthCheck": {"command": ["CMD", "redis-cli", "ping"], "interval": 10, "timeout": 5, "retries": 10},
                "logConfiguration": self._logs(cfg, "redis"),
            })
            server["dependsOn"].append({"containerName": "redis", "condition": "HEALTHY"})
        task = {
            "family": self._service(cfg),
            "networkMode": "awsvpc",
            "requiresCompatibilities": ["FARGATE"],
            "cpu": str(cfg.get("ECS_TASK_CPU")),
            "memory": str(cfg.get("ECS_TASK_MEMORY")),
            "executionRoleArn": exec_role,
            "containerDefinitions": containers,
        }
        if volumes:
            task["volumes"] = volumes
        if cfg.get("ECS_TASK_ROLE_ARN"):
            task["taskRoleArn"] = cfg.get("ECS_TASK_ROLE_ARN")
        return task

    def deploy(self, cfg, env, ctx):
        from ..render import checksum

        account = self._json(cfg, "sts", "get-caller-identity")["Account"]
        secret_payload = {k: v for k, v in env.items() if is_secret(k)}
        if cfg.postgres_container:
            secret_payload["POSTGRES_PASSWORD"] = cfg.get("DEEPAGENTS_POSTGRES_PASSWORD")
        server_arn = self._put_secret(cfg, self._secret_name(cfg, "server"), secret_payload)
        registry_arn = self._put_secret(cfg, self._secret_name(cfg, "registry"),
                                        {"username": cfg.get("REGISTRY_USERNAME"), "password": cfg.get("REGISTRY_PASSWORD")})
        exec_role = self._exec_role(cfg, account, [server_arn, registry_arn])

        log_group = f"/ecs/{self._service(cfg)}"
        groups = self._json(cfg, "logs", "describe-log-groups", "--log-group-name-prefix", log_group) or {}
        if not any(g.get("logGroupName") == log_group for g in groups.get("logGroups", [])):
            run(self._aws(cfg, "logs", "create-log-group", "--log-group-name", log_group))

        task = self.task_definition(cfg, env, server_arn, registry_arn, exec_role, checksum(env))
        path = os.path.join(self.out_dir, "ecs-task-definition.json")
        write_private(path, json.dumps(task, indent=2) + "\n")
        task_arn = self._json(cfg, "ecs", "register-task-definition", "--cli-input-json",
                              "file://" + path.replace("\\", "/"))["taskDefinition"]["taskDefinitionArn"]
        ok(f"Registered task definition {task_arn.split('/')[-1]}")

        extra = []
        if cfg.get("ECS_SERVICE_CONNECT_NAMESPACE"):
            extra += ["--service-connect-configuration", json.dumps({
                "enabled": True, "namespace": cfg.get("ECS_SERVICE_CONNECT_NAMESPACE"),
                "services": [{"portName": "deepagents", "discoveryName": "deepagents",
                              "clientAliases": [{"port": 8000, "dnsName": "deepagents"}]}]})]
        if cfg.get("ECS_TARGET_GROUP_ARN"):
            extra += ["--load-balancers", json.dumps([{"targetGroupArn": cfg.get("ECS_TARGET_GROUP_ARN"),
                                                       "containerName": "deepagents", "containerPort": 8000}]),
                      "--health-check-grace-period-seconds", "180"]
        service = self._service(cfg)
        described = self._json(cfg, "ecs", "describe-services", "--cluster", cfg.get("ECS_CLUSTER"), "--services", service)
        if any(s.get("status") == "ACTIVE" for s in described.get("services", [])):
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

    def status(self, cfg, ctx):
        service = self._service(cfg)
        info(f"Waiting for ECS service {service} to become stable (up to 15 minutes) ...")
        deadline = time.time() + 900
        while True:
            described = self._json(cfg, "ecs", "describe-services", "--cluster", cfg.get("ECS_CLUSTER"),
                                   "--services", service, log_output=False)
            svc = (described.get("services") or [{}])[0]
            primary = next((d for d in svc.get("deployments", []) if d.get("status") == "PRIMARY"), {})
            rollout = primary.get("rolloutState")
            if rollout == "COMPLETED" and svc.get("runningCount", 0) >= svc.get("desiredCount", 1):
                break
            if rollout == "FAILED" or time.time() > deadline:
                events = [e.get("message", "") for e in svc.get("events", [])[:3]]
                return False, [("ECS service", f"{service}: rollout {rollout or 'unknown'}"),
                               ("Recent events", " / ".join(events) or "none"),
                               ("Logs", f"CloudWatch /ecs/{service}")]
            time.sleep(15)
        rows = [("ECS service", f"{service}: {svc['runningCount']}/{svc['desiredCount']} tasks running")]
        if cfg.get("ECS_SERVICE_CONNECT_NAMESPACE"):
            rows.append(("Service Connect address", "http://deepagents:8000"))
        if cfg.get("DEEPAGENTS_URL"):
            rows.append(("Load balancer address", cfg.get("DEEPAGENTS_URL")))
        return True, rows
