"""Deployment platforms for the DeepAgents server."""

from ..util import which


class Context:
    def __init__(self, out_dir, options):
        self.out_dir = out_dir
        self.options = options
        self.postgres_password_generated = False


class Platform:
    key = ""
    label = ""
    tools = ()

    def __init__(self, out_dir):
        self.out_dir = out_dir

    def check_tools(self, report):
        for tool, hint in self.tools:
            if not which(tool):
                report.error(f"'{tool}' was not found on PATH. {hint}")

    def validate(self, cfg, report):
        pass

    def preflight(self, cfg, report, ctx):
        pass

    def postgres_url(self, cfg):
        raise NotImplementedError

    def redis_url(self, cfg):
        raise NotImplementedError

    def fetch_existing_token(self, cfg):
        return None

    def fetch_existing_postgres_password(self, cfg):
        return None

    def plan(self, cfg):
        return []

    def deploy(self, cfg, env, ctx):
        raise NotImplementedError

    def status(self, cfg, ctx):
        """Return (ok, [(label, value)]) after the platform reports the deployment finished."""
        return True, []


def get_platform(key, out_dir):
    if key == "compose":
        from .compose import ComposePlatform

        return ComposePlatform(out_dir)
    if key == "kubernetes":
        from .kubernetes import KubernetesPlatform

        return KubernetesPlatform(out_dir)
    if key == "ecs":
        from .ecs import EcsPlatform

        return EcsPlatform(out_dir)
    if key == "aca":
        from .aca import AcaPlatform

        return AcaPlatform(out_dir)
    raise ValueError(key)
