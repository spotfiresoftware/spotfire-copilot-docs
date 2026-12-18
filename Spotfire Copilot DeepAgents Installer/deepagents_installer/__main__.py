"""Spotfire Copilot DeepAgents installer: python -m deepagents_installer [options]."""

import argparse
import os
import shutil
import sys
from datetime import datetime

from . import interactive, render
from .config import INSTALLER_DIR, PLATFORM_ALIASES, PLATFORMS, Config, Report, validate_server
from .envfile import update as update_env
from .platforms import Context, get_platform
from .util import InstallerError, disable_color, error, info, ok, open_log, plain, section, warn, write_private

EXIT_OK, EXIT_FAILED, EXIT_INVALID, EXIT_PREFLIGHT = 0, 1, 2, 3


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="install", description="Deploy the Spotfire Copilot DeepAgents (OSS) server.")
    parser.add_argument("--interactive", "-i", action="store_true", help="guided questionnaire; saves answers to the env files")
    parser.add_argument("--env-file", default=os.path.join(INSTALLER_DIR, "deepagents.env"),
                        help="server settings (default: deepagents.env)")
    parser.add_argument("--platform-file", default=os.path.join(INSTALLER_DIR, "platform.env"),
                        help="deployment settings (default: platform.env)")
    parser.add_argument("--platform", help="compose | kubernetes | ecs | aca (overrides DEPLOY_PLATFORM)")
    parser.add_argument("--output-dir", default=os.path.join(INSTALLER_DIR, "deploy"), help="generated files (default: deploy/)")
    parser.add_argument("--validate-only", action="store_true", help="validate settings and run pre-flight checks only")
    parser.add_argument("--render-only", action="store_true", help="write the deployment files but do not deploy")
    parser.add_argument("--yes", "-y", action="store_true", help="do not ask for confirmation before deploying")
    parser.add_argument("--rotate-token", action="store_true", help="replace the A2A bearer token")
    parser.add_argument("--allow-unlisted-versions", action="store_true",
                        help="allow an image/chart pair not listed in versions.json")
    parser.add_argument("--no-color", action="store_true")
    return parser.parse_args(argv)


def _ensure_file(path, example_name):
    if os.path.isfile(path):
        return False
    with open(os.path.join(INSTALLER_DIR, example_name), "r", encoding="utf-8") as handle:
        write_private(path, handle.read())
    return True


def _print_report(report, title):
    for message in report.warnings:
        warn(message)
    if report.errors:
        error(f"{title}: {len(report.errors)} problem(s) must be fixed before anything is changed:")
        for message in report.errors:
            plain(f"   - {message}")
        return False
    return True


def _new_config(args, overrides=None):
    cfg = Config(args.env_file, args.platform_file)
    cfg.allow_unlisted = args.allow_unlisted_versions
    if args.platform:
        value = args.platform.strip().lower()
        cfg.set("DEPLOY_PLATFORM", PLATFORM_ALIASES.get(value, value))
    cfg.overrides.update(overrides or {})
    return cfg


def _resolve_platform(cfg, out_dir):
    if not cfg.platform:
        if not sys.stdin.isatty():
            raise InstallerError("DEPLOY_PLATFORM is not set in platform.env (or pass --platform)")
        section("Deployment platform")
        choice = interactive.choose_platform(cfg)
        cfg.set("DEPLOY_PLATFORM", choice)
        update_env(cfg.platform_path, {"DEPLOY_PLATFORM": choice})
    if cfg.platform not in PLATFORMS:
        raise InstallerError(f"Unknown DEPLOY_PLATFORM '{cfg.platform}'. Use one of: {', '.join(PLATFORMS)}")
    return get_platform(cfg.platform, out_dir)


def _backup_outputs(out_dir):
    names = [n for n in os.listdir(out_dir) if os.path.isfile(os.path.join(out_dir, n)) and n != "install.log"]
    if not names:
        return None
    target = os.path.join(out_dir, "backups", datetime.now().strftime("%Y%m%d-%H%M%S"))
    os.makedirs(target, exist_ok=True)
    for name in names:
        shutil.copy2(os.path.join(out_dir, name), os.path.join(target, name))
    return target


def main(argv=None):
    args = parse_args(argv)
    if args.no_color:
        disable_color()
    out_dir = os.path.abspath(args.output_dir)
    os.makedirs(out_dir, exist_ok=True)
    open_log(os.path.join(out_dir, "install.log"))
    plain("Spotfire Copilot DeepAgents installer")

    if not os.path.isfile(args.env_file):
        if not args.interactive:
            error(f"{args.env_file} not found.")
            plain("  Copy deepagents.env.example to deepagents.env and edit it, or run with --interactive.")
            return EXIT_INVALID
        _ensure_file(args.env_file, "deepagents.env.example")
    if _ensure_file(args.platform_file, "platform.env.example"):
        info(f"Created {args.platform_file} from platform.env.example")

    cfg = _new_config(args)
    if args.interactive:
        proceed = interactive.run(cfg)
        cfg = _new_config(args)
        if not proceed:
            info("Run the installer again without --interactive when you are ready to deploy.")
            return EXIT_OK

    platform = _resolve_platform(cfg, out_dir)
    ctx = Context(out_dir, args)

    section(f"Validating configuration ({platform.label})")
    report = Report()
    validate_server(cfg, report)
    platform.validate(cfg, report)
    platform.check_tools(report)
    if not _print_report(report, "Configuration"):
        return EXIT_INVALID
    ok("Configuration is valid")

    if cfg.postgres_container:
        _, ctx.postgres_password_generated = render.resolve_postgres_password(cfg, platform)

    section("Pre-flight checks")
    report = Report()
    platform.preflight(cfg, report, ctx)
    if not _print_report(report, "Pre-flight"):
        return EXIT_PREFLIGHT
    ok("Pre-flight checks passed")
    if args.validate_only:
        ok("Validation complete; nothing was changed (--validate-only).")
        return EXIT_OK

    section("A2A bearer token")
    if cfg.postgres_container and ctx.postgres_password_generated:
        render.save_postgres_password(cfg)
        ok("Generated a Postgres password and saved it to platform.env (DEEPAGENTS_POSTGRES_PASSWORD)")
    _, note = render.resolve_token(cfg, platform, args.rotate_token)
    info(note)

    section("Generating deployment files")
    backup_dir = _backup_outputs(out_dir)
    if backup_dir:
        info(f"Previous files backed up to {backup_dir}")
    env = render.runtime_env(cfg, platform)
    ok(f"Wrote {render.write_runtime_file(env, out_dir)}")
    if args.render_only:
        ok("Files generated; nothing was deployed (--render-only).")
        return EXIT_OK

    section("Deployment plan")
    plain(f"  Platform: {platform.label}")
    plain(f"  Image:    {cfg.image}")
    plain(f"  Model:    {env.get('DEEPAGENTS_MODEL')}")
    plain(f"  Agents:   {env.get('AGENTS_ENABLED') or '(overlay agents only)'}")
    for line in platform.plan(cfg):
        plain(f"  - {line}")
    if not args.yes and sys.stdin.isatty() and not interactive.confirm("Deploy now?"):
        info("Nothing was deployed. Re-run when ready (the generated files are kept).")
        return EXIT_OK

    section("Deploying")
    platform.deploy(cfg, env, ctx)

    section("Status")
    success, rows = platform.status(cfg, ctx)
    rows += [("Enabled agents", env.get("AGENTS_ENABLED") or "(overlay agents only)"),
             ("A2A bearer token", f"A2A_BEARER_TOKENS in {cfg.server_path}"),
             ("Config files", out_dir)]
    width = max(len(label) for label, _ in rows)
    for label, value in rows:
        plain(f"  {label.ljust(width)}  {value}")
    plain()
    if not success:
        error("The deployment did not finish. Fix the issue above and re-run; re-runs keep the token and data.")
        return EXIT_FAILED
    ok("DeepAgents server deployed. Register each agent in the Admin Console at <address>/a2a/<agent_id> "
       "with auth type bearer and the A2A token.")
    return EXIT_OK


def entry():
    try:
        code = main()
    except InstallerError as exc:
        error(str(exc))
        code = EXIT_FAILED
    except KeyboardInterrupt:
        error("Interrupted")
        code = 130
    sys.exit(code)


if __name__ == "__main__":
    entry()
