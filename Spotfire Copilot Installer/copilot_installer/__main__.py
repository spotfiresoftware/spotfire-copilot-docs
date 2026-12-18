"""Spotfire Copilot installer entry point: python -m copilot_installer [options]."""

import argparse
import os
import secrets
import shutil
import sys
from datetime import datetime

from . import credentials, envfile, interactive, render
from .config import INSTALLER_DIR, PLATFORM_ALIASES, PLATFORMS, Config, Report, validate_app
from .health import FAIL, SKIP, Check
from .platforms import Context, get_platform
from .util import (InstallerError, disable_color, error, info, ok, open_log, plain, register_secret,
                   section, warn, write_private)

EXIT_OK, EXIT_FAILED, EXIT_INVALID, EXIT_PREFLIGHT = 0, 1, 2, 3


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="install",
        description="Install or upgrade the Spotfire Copilot Orchestrator and Admin Console.",
    )
    parser.add_argument("--interactive", "-i", action="store_true", help="guided questionnaire; saves answers to the env files")
    parser.add_argument("--env-file", default=os.path.join(INSTALLER_DIR, "copilot.env"), help="application settings (default: copilot.env)")
    parser.add_argument("--platform-file", default=os.path.join(INSTALLER_DIR, "platform.env"), help="platform settings (default: platform.env)")
    parser.add_argument("--platform", help="compose | kubernetes | ecs | aca (overrides DEPLOY_PLATFORM)")
    parser.add_argument("--output-dir", default=os.path.join(INSTALLER_DIR, "deploy"), help="generated files (default: deploy/)")
    parser.add_argument("--validate-only", action="store_true", help="validate settings and run pre-flight checks only")
    parser.add_argument("--render-only", action="store_true", help="write the deployment files but do not deploy")
    parser.add_argument("--yes", "-y", action="store_true", help="do not ask for confirmation before deploying")
    parser.add_argument("--rotate-credentials", nargs="+", default=[], choices=credentials.ROTATE_CHOICES,
                        metavar="{admin,oauth,secret-key,all}", help="replace existing credentials")
    parser.add_argument("--skip-db-check", action="store_true", help="skip the PostgreSQL connectivity check")
    parser.add_argument("--skip-health-check", action="store_true", help="skip post-deployment verification")
    parser.add_argument("--allow-unlisted-versions", action="store_true",
                        help="allow image/chart versions not listed in versions.json")
    parser.add_argument("--no-color", action="store_true")
    return parser.parse_args(argv)


def _ensure_file(path, example_name):
    if os.path.isfile(path):
        return False
    example = os.path.join(INSTALLER_DIR, example_name)
    with open(example, "r", encoding="utf-8") as handle:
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


def _resolve_platform(cfg, args):
    if args.platform:
        value = args.platform.strip().lower()
        cfg.set("DEPLOY_PLATFORM", PLATFORM_ALIASES.get(value, value))
    if not cfg.platform:
        if not sys.stdin.isatty():
            raise InstallerError("DEPLOY_PLATFORM is not set in platform.env (or pass --platform)")
        section("Deployment platform")
        choice = interactive.choose_platform(cfg)
        cfg.set("DEPLOY_PLATFORM", choice)
        envfile.update(cfg.platform_path, {"DEPLOY_PLATFORM": choice})
        info(f"Saved DEPLOY_PLATFORM={choice} to {os.path.basename(cfg.platform_path)}")
    if cfg.platform not in PLATFORMS:
        raise InstallerError(f"Unknown DEPLOY_PLATFORM '{cfg.platform}'. Use one of: {', '.join(PLATFORMS)}")
    return get_platform(cfg.platform)


def _backup_outputs(out_dir):
    names = [n for n in os.listdir(out_dir) if os.path.isfile(os.path.join(out_dir, n))
             and n not in ("install.log", "initial-credentials.txt")]
    if not names:
        return None
    target = os.path.join(out_dir, "backups", datetime.now().strftime("%Y%m%d-%H%M%S"))
    os.makedirs(target, exist_ok=True)
    for name in names:
        shutil.copy2(os.path.join(out_dir, name), os.path.join(target, name))
    return target


def _print_new_credentials(plaintext, path):
    section("New credentials - save them now")
    if plaintext.get("ADMIN_PASSWORD"):
        sys.stdout.write(f"  Admin Console user:      admin\n  Admin Console password:  {plaintext['ADMIN_PASSWORD']}\n")
    if plaintext.get("OAUTH2_CLIENT_SECRET"):
        sys.stdout.write(f"  OAuth2 client ID:        {plaintext['OAUTH2_CLIENT_ID']}\n  OAuth2 client secret:    {plaintext['OAUTH2_CLIENT_SECRET']}\n")
    sys.stdout.flush()
    warn(f"These plaintext values are also in {path} (owner-only). Move them to your vault and delete that file.")


def _summary(cfg, platform, checks, out_dir):
    section("Result")
    width = max([len(c.name) for c in checks] + [10])
    for check in checks:
        plain(f"  [{check.status:4}] {check.name.ljust(width)}  {check.detail}")
    failed = [c for c in checks if c.status == FAIL]
    plain()
    for label, url in platform.urls(cfg):
        plain(f"  {label:14} {url}")
    plain(f"  {'Config files':14} {out_dir}")
    plain()
    if failed:
        error(f"Installation finished with {len(failed)} failed check(s). Fix the issue(s) above and re-run; "
              "re-runs are safe and keep your credentials and data.")
        return EXIT_FAILED
    ok(f"Spotfire Copilot {cfg.get('IMAGE_TAG')} is deployed on {PLATFORMS[cfg.platform]}.")
    return EXIT_OK


def main(argv=None):
    args = parse_args(argv)
    if args.no_color:
        disable_color()
    out_dir = os.path.abspath(args.output_dir)
    os.makedirs(out_dir, exist_ok=True)
    open_log(os.path.join(out_dir, "install.log"))

    plain("Spotfire Copilot installer - Orchestrator and Admin Console")

    if not os.path.isfile(args.env_file):
        if not args.interactive:
            error(f"{args.env_file} not found.")
            plain("  Copy copilot.env.example to copilot.env and edit it, or run the guided setup with --interactive.")
            return EXIT_INVALID
        _ensure_file(args.env_file, "copilot.env.example")
    if _ensure_file(args.platform_file, "platform.env.example"):
        info(f"Created {args.platform_file} from platform.env.example")

    cfg = Config(args.env_file, args.platform_file)
    cfg.allow_unlisted = args.allow_unlisted_versions
    if args.platform:
        value = args.platform.strip().lower()
        cfg.set("DEPLOY_PLATFORM", PLATFORM_ALIASES.get(value, value))

    if args.interactive:
        proceed = interactive.run(cfg, out_dir)
        overrides = dict(cfg.overrides) if args.platform else {}
        cfg = Config(args.env_file, args.platform_file)
        cfg.allow_unlisted = args.allow_unlisted_versions
        cfg.overrides.update(overrides)
        if not proceed:
            info("Run the installer again without --interactive when you are ready to deploy.")
            return EXIT_OK

    for key in ("REGISTRY_PASSWORD", "POSTGRES_PASSWORD", "SECRET_KEY", "ADMIN_PASSWORD", "OAUTH2_CLIENT_SECRET",
                "AZURE_OPENAI_API_KEY", "OPENAI_API_KEY", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
                "GEMINI_API_KEY", "NVIDIA_API_KEY"):
        register_secret(cfg.get(key))

    platform = _resolve_platform(cfg, args)
    ctx = Context(out_dir, args)

    section(f"Validating configuration ({platform.label})")
    report = Report()
    validate_app(cfg, report)
    if cfg.flag("POSTGRES_CREATE") and not platform.supports_db_create:
        report.error(f"POSTGRES_CREATE=true is not supported on {platform.label}. "
                     "Create a managed PostgreSQL database and set POSTGRES_HOST / POSTGRES_PASSWORD")
    if cfg.credentials_source == "external" and cfg.platform == "compose":
        report.error("CREDENTIALS_SOURCE=external is not available for Docker Compose; use generate or provided")
    platform.validate(cfg, report)
    platform.check_tools(report)
    if not _print_report(report, "Configuration"):
        return EXIT_INVALID
    ok("Configuration is valid")

    if cfg.flag("POSTGRES_CREATE"):
        cfg.set("POSTGRES_SSLMODE", "disable")
        cfg.set("POSTGRES_HOST", platform.database_host(cfg))
        if not cfg.get("POSTGRES_PASSWORD"):
            cfg.set("POSTGRES_PASSWORD", secrets.token_urlsafe(24))
            register_secret(cfg.get("POSTGRES_PASSWORD"))
            ctx.postgres_password_generated = True

    section("Pre-flight checks")
    report = Report()
    platform.preflight(cfg, report, ctx)
    if not _print_report(report, "Pre-flight"):
        return EXIT_PREFLIGHT
    ok("Pre-flight checks passed")
    if args.validate_only:
        ok("Validation complete; nothing was changed (--validate-only).")
        return EXIT_OK

    if cfg.flag("POSTGRES_CREATE"):
        envfile.update(cfg.app_path, {k: cfg.get(k) for k in
                                      ("POSTGRES_CREATE", "POSTGRES_HOST", "POSTGRES_PASSWORD", "POSTGRES_SSLMODE")})
        if ctx.postgres_password_generated:
            ok(f"Generated a PostgreSQL password and saved it to {os.path.basename(cfg.app_path)}")

    section("Credentials")
    existing = render.read_existing_credentials(out_dir)
    if not existing and cfg.credentials_source != "external":
        existing = platform.fetch_existing_credentials(cfg)
        if existing:
            info("Found existing credentials in the platform secret store; they will be reused")
    plaintext_path = os.path.join(out_dir, "initial-credentials.txt")
    plaintext_before = credentials.load_plaintext(plaintext_path)
    creds = credentials.resolve(cfg, existing, plaintext_before, args.rotate_credentials)
    ctx.creds = creds
    ctx.plaintext = creds.plaintext
    if creds.external:
        info(f"Credentials are referenced from {cfg.get('EXTERNAL_CREDENTIALS_REF')}")
    elif creds.changes:
        for change in creds.changes:
            info(change)
    else:
        ok("Reusing existing credentials")
    new_plaintext = {k: v for k, v in creds.plaintext.items() if plaintext_before.get(k) != v}
    if new_plaintext and cfg.credentials_source == "generate":
        credentials.save_plaintext(plaintext_path, creds.plaintext)

    section("Generating deployment files")
    backup_dir = _backup_outputs(out_dir)
    if backup_dir:
        info(f"Previous files backed up to {backup_dir}")
    rendered = render.build(cfg, creds, platform)
    for path in render.write_files(cfg, rendered, out_dir):
        ok(f"Wrote {path}")
    if new_plaintext and cfg.credentials_source == "generate":
        _print_new_credentials(creds.plaintext, plaintext_path)
    if args.render_only:
        ok("Files generated; nothing was deployed (--render-only).")
        return EXIT_OK

    section("Deployment plan")
    plain(f"  Platform:      {platform.label}")
    plain(f"  Image:         {cfg.image}")
    plain(f"  Admin Console: {'yes' if cfg.admin_enabled else 'no'}")
    plain(f"  LLM:           {cfg.provider} / {cfg.get('LLM_MODEL')}")
    for line in platform.plan(cfg):
        plain(f"  - {line}")
    if not args.yes and sys.stdin.isatty() and not interactive.confirm("Deploy now?"):
        info("Nothing was deployed. Re-run when ready (the generated files are kept).")
        return EXIT_OK

    section("Deploying")
    platform.deploy(cfg, rendered, ctx)
    ok("Deployment submitted")

    if args.skip_health_check:
        checks = [Check("Post-install verification", SKIP, "--skip-health-check")]
    else:
        section("Verifying")
        checks = platform.verify(cfg, rendered, ctx)
    return _summary(cfg, platform, checks, out_dir)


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
