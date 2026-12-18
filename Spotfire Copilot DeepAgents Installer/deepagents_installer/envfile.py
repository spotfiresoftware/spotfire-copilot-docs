"""Strict KEY=VALUE env-file parsing and writing. Files are data, never executed."""

import os
import re
import shutil

from .util import InstallerError, write_private

KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SAFE_RE = re.compile(r"^[A-Za-z0-9_./:@,+=%-]*$")


def _parse_value(raw, path, lineno):
    value = raw.strip()
    if value.startswith("'"):
        if len(value) < 2 or not value.endswith("'"):
            raise InstallerError(f"{path}:{lineno}: unterminated single quote")
        return value[1:-1]
    if value.startswith('"'):
        if len(value) < 2 or not value.endswith('"'):
            raise InstallerError(f"{path}:{lineno}: unterminated double quote")
        inner = value[1:-1]
        out, i = [], 0
        while i < len(inner):
            ch = inner[i]
            if ch == "\\" and i + 1 < len(inner):
                nxt = inner[i + 1]
                out.append({"n": "\n", "t": "\t"}.get(nxt, nxt))
                i += 2
            elif ch == "$" and inner[i + 1 : i + 2] == "$":
                out.append("$")
                i += 2
            else:
                out.append(ch)
                i += 1
        return "".join(out)
    hash_pos = value.find(" #")
    if hash_pos != -1:
        value = value[:hash_pos].rstrip()
    return value


def parse(path):
    """Return an ordered dict of KEY -> value. Raises InstallerError on malformed lines."""
    values = {}
    with open(path, "r", encoding="utf-8-sig") as handle:
        for lineno, line in enumerate(handle, 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("export "):
                stripped = stripped[len("export ") :].lstrip()
            key, sep, raw = stripped.partition("=")
            key = key.strip()
            if not sep:
                raise InstallerError(f"{path}:{lineno}: expected KEY=VALUE, got: {stripped[:40]}")
            if not KEY_RE.match(key):
                raise InstallerError(f"{path}:{lineno}: invalid key name '{key}'")
            values[key] = _parse_value(raw, path, lineno)
    return values


def load_optional(path):
    return parse(path) if path and os.path.isfile(path) else {}


def quote(value):
    value = "" if value is None else str(value)
    if _SAFE_RE.match(value):
        return value
    if "'" not in value and "\n" not in value:
        return f"'{value}'"
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("$", "$$")
    return f'"{escaped}"'


def backup(path, backup_dir=None):
    if not os.path.isfile(path):
        return None
    if backup_dir:
        os.makedirs(backup_dir, exist_ok=True)
        target = os.path.join(backup_dir, os.path.basename(path))
    else:
        target = f"{path}.bak"
    shutil.copy2(path, target)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target


def update(path, updates, template=None):
    """Set keys in an env file, keeping comments and layout.

    An active `KEY=` line is replaced in place; otherwise a commented `#KEY=`
    placeholder is activated; otherwise the key is appended. A value of None
    comments out an active line.
    """
    if not os.path.isfile(path):
        if template and os.path.isfile(template):
            with open(template, "r", encoding="utf-8") as handle:
                lines = handle.read().splitlines()
        else:
            lines = []
    else:
        backup(path)
        with open(path, "r", encoding="utf-8-sig") as handle:
            lines = handle.read().splitlines()

    pending = dict(updates)
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#") or "=" not in stripped:
            continue
        key = stripped.split("=", 1)[0].replace("export ", "").strip()
        if key in pending:
            value = pending.pop(key)
            lines[idx] = f"#{stripped}" if value is None else f"{key}={quote(value)}"
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("#") or "=" not in stripped:
            continue
        key = stripped.lstrip("#").split("=", 1)[0].strip()
        if KEY_RE.match(key) and key in pending and pending[key] not in (None, ""):
            lines[idx] = f"{key}={quote(pending.pop(key))}"
    pending = {k: v for k, v in pending.items() if v not in (None, "")}
    if pending:
        lines.append("")
        lines.extend(f"{key}={quote(value)}" for key, value in pending.items())
    write_private(path, "\n".join(lines) + "\n")


def render(header, sections):
    """Render a generated env file. sections: list of (title, [(key, value)])."""
    out = [f"# {line}" if line else "#" for line in header] + [""]
    for title, items in sections:
        if not items:
            continue
        out.append(f"# --- {title} " + "-" * max(3, 70 - len(title)))
        for key, value in items:
            if key.startswith("#"):
                out.append(key)
            else:
                out.append(f"{key}={quote(value)}")
        out.append("")
    return "\n".join(out)
