"""Deployment platforms. Each one validates, deploys and verifies the same rendered config."""

from ..util import which


class Context:
    def __init__(self, out_dir, options):
        self.out_dir = out_dir
        self.options = options
        self.creds = None
        self.plaintext = {}
        self.postgres_password_generated = False


class Platform:
    key = ""
    label = ""
    tools = ()
    supports_db_create = False

    def check_tools(self, report):
        for tool, hint in self.tools:
            if not which(tool):
                report.error(f"'{tool}' was not found on PATH. {hint}")

    def validate(self, cfg, report):
        pass

    def preflight(self, cfg, report, ctx):
        pass

    def database_host(self, cfg):
        return cfg.get("POSTGRES_HOST")

    def orchestrator_internal_url(self, cfg):
        raise NotImplementedError

    def default_cors(self, cfg):
        return None

    def fetch_existing_credentials(self, cfg):
        return {}

    def plan(self, cfg):
        return []

    def deploy(self, cfg, rendered, ctx):
        raise NotImplementedError

    def verify(self, cfg, rendered, ctx):
        return []

    def urls(self, cfg):
        return []


def get_platform(key):
    if key == "compose":
        from .compose import ComposePlatform

        return ComposePlatform()
    if key == "kubernetes":
        from .kubernetes import KubernetesPlatform

        return KubernetesPlatform()
    if key == "ecs":
        from .ecs import EcsPlatform

        return EcsPlatform()
    if key == "aca":
        from .aca import AcaPlatform

        return AcaPlatform()
    raise ValueError(key)
