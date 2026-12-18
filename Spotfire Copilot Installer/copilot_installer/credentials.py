"""Orchestrator / Admin Console credentials: generate, reuse, rotate."""

import importlib.util
import os
import secrets

from . import envfile
from .config import INSTALLER_DIR
from .util import InstallerError, register_secret, write_private

CRED_KEYS = ("SECRET_KEY", "HASHED_ADMIN_PASSWORD", "OAUTH2_CLIENT_ID", "OAUTH2_CLIENT_SECRET_HASH")
ROTATE_CHOICES = ("admin", "oauth", "secret-key", "all")


class Credentials:
    def __init__(self, values=None, plaintext=None, changes=None, external=False):
        self.values = values or {}
        self.plaintext = plaintext or {}
        self.changes = changes or []
        self.external = external


def _load_generator():
    path = os.path.join(INSTALLER_DIR, "generate_credentials.py")
    if not os.path.isfile(path):
        raise InstallerError(f"generate_credentials.py not found next to the installer: {path}")
    spec = importlib.util.spec_from_file_location("generate_credentials", path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except SystemExit as exc:
        raise InstallerError("bcrypt is required to hash credentials. Install it with: pip install bcrypt") from exc
    return module


def _matches(plain, hashed):
    try:
        import bcrypt

        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def resolve(cfg, existing, plaintext_existing, rotate):
    """Return the credentials to deploy.

    existing: values already deployed (from deploy/orchestrator.env or the platform secret store).
    rotate:   subset of ROTATE_CHOICES requested on the command line.
    """
    source = cfg.credentials_source
    rotate = set(ROTATE_CHOICES[:3]) if "all" in rotate else set(rotate)
    if rotate and source != "generate":
        raise InstallerError("--rotate-credentials only applies when CREDENTIALS_SOURCE=generate")
    if source == "external":
        return Credentials(external=True)

    generator = None

    def gen():
        nonlocal generator
        generator = generator or _load_generator()
        return generator

    values = {key: existing[key] for key in CRED_KEYS if existing.get(key)}
    plaintext = dict(plaintext_existing)
    changes = []

    if source == "provided":
        for key in ("SECRET_KEY", "OAUTH2_CLIENT_ID"):
            if values.get(key) != cfg.get(key):
                changes.append(f"{key} set from copilot.env")
            values[key] = cfg.get(key)
        for plain_key, hash_key, label in (
            ("ADMIN_PASSWORD", "HASHED_ADMIN_PASSWORD", "admin password"),
            ("OAUTH2_CLIENT_SECRET", "OAUTH2_CLIENT_SECRET_HASH", "OAuth2 client secret"),
        ):
            if cfg.get(hash_key):
                if values.get(hash_key) != cfg.get(hash_key):
                    changes.append(f"{label} hash set from copilot.env")
                values[hash_key] = cfg.get(hash_key)
                continue
            plain = cfg.get(plain_key)
            # Re-hashing the same plaintext gives a new hash; keep the old one so reruns stay no-ops.
            if not (values.get(hash_key) and _matches(plain, values[hash_key])):
                values[hash_key] = gen().hash_password(plain)
                changes.append(f"{label} hashed from copilot.env")
            plaintext[plain_key] = plain
        plaintext["OAUTH2_CLIENT_ID"] = values["OAUTH2_CLIENT_ID"]
    else:
        if "secret-key" in rotate or not values.get("SECRET_KEY"):
            values["SECRET_KEY"] = secrets.token_hex(32)
            changes.append("SECRET_KEY generated" + (" (rotated: existing sessions and tokens are invalidated)" if "secret-key" in rotate else ""))
        if "admin" in rotate or not values.get("HASHED_ADMIN_PASSWORD"):
            password = gen().generate_secure_password()
            values["HASHED_ADMIN_PASSWORD"] = gen().hash_password(password)
            plaintext["ADMIN_PASSWORD"] = password
            changes.append("admin password generated")
        if "oauth" in rotate or not values.get("OAUTH2_CLIENT_SECRET_HASH") or not values.get("OAUTH2_CLIENT_ID"):
            client_id = values.get("OAUTH2_CLIENT_ID") or gen().generate_client_id()
            client_secret = gen().generate_client_secret()
            values["OAUTH2_CLIENT_ID"] = client_id
            values["OAUTH2_CLIENT_SECRET_HASH"] = gen().hash_password(client_secret)
            plaintext["OAUTH2_CLIENT_ID"] = client_id
            plaintext["OAUTH2_CLIENT_SECRET"] = client_secret
            changes.append("OAuth2 client secret generated")

    for value in list(values.values()) + list(plaintext.values()):
        register_secret(value)
    return Credentials(values, plaintext, changes)


def load_plaintext(path):
    values = envfile.load_optional(path)
    for value in values.values():
        register_secret(value)
    return values


def save_plaintext(path, plaintext):
    if not plaintext:
        return
    lines = [
        "# Spotfire Copilot - initial credentials (plaintext).",
        "# Store these in your password manager / vault, then delete this file.",
        "# The deployment only uses the bcrypt hashes; these values cannot be recovered from them.",
        "#",
        "# Admin Console login: user 'admin' with ADMIN_PASSWORD.",
        "# Spotfire (Administration Manager) OAuth2 client: OAUTH2_CLIENT_ID / OAUTH2_CLIENT_SECRET.",
        "",
    ]
    for key in ("ADMIN_PASSWORD", "OAUTH2_CLIENT_ID", "OAUTH2_CLIENT_SECRET"):
        if plaintext.get(key):
            lines.append(f"{key}={envfile.quote(plaintext[key])}")
    write_private(path, "\n".join(lines) + "\n")
