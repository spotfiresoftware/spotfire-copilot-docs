"""Console output, logging with secret redaction, and subprocess helpers."""

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime


class InstallerError(Exception):
    """A failure that should stop the installer with a clear message."""


_SECRETS = set()
_LOG_FILE = None
_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")

if os.name == "nt" and _COLOR:
    os.system("")  # enables ANSI escape processing in Windows consoles


def disable_color():
    global _COLOR
    _COLOR = False


def register_secret(value):
    if value and len(str(value)) >= 4:
        _SECRETS.add(str(value))


def redact(text):
    text = str(text)
    for secret in sorted(_SECRETS, key=len, reverse=True):
        text = text.replace(secret, "****")
    return text


def open_log(path):
    global _LOG_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    _LOG_FILE = os.fdopen(fd, "a", encoding="utf-8")
    _LOG_FILE.write(f"\n===== {datetime.now().isoformat(timespec='seconds')} =====\n")


def _paint(code, text):
    return f"\033[{code}m{text}\033[0m" if _COLOR else text


def _emit(prefix, color, message, stream=None):
    message = redact(message)
    stream = stream or sys.stdout
    print(_paint(color, prefix) + message if prefix else message, file=stream, flush=True)
    if _LOG_FILE:
        _LOG_FILE.write(f"{prefix}{message}\n")
        _LOG_FILE.flush()


def section(title):
    _emit("", "1;35", "")
    _emit("", "1;35", _paint("1;35", f"== {title} =="))


def info(message):
    _emit("INFO: ", "36", message)


def ok(message):
    _emit("OK:   ", "32", message)


def warn(message):
    _emit("WARN: ", "33", message, sys.stderr)


def error(message):
    _emit("ERROR: ", "31", message, sys.stderr)


def plain(message=""):
    _emit("", "0", message)


def log_only(message):
    if _LOG_FILE:
        _LOG_FILE.write(redact(message) + "\n")
        _LOG_FILE.flush()


def which(name):
    return shutil.which(name)


def run(cmd, *, input_text=None, check=True, env=None, cwd=None, timeout=None, log_output=True):
    """Run a command (list form, never through a shell) and capture its output.

    Use log_output=False when stdout can contain secrets.
    """
    exe = shutil.which(cmd[0]) or cmd[0]
    full = [exe] + list(cmd[1:])
    log_only("$ " + " ".join(cmd))
    run_env = None
    if env:
        run_env = dict(os.environ)
        run_env.update(env)
    try:
        result = subprocess.run(
            full,
            input=input_text,
            text=True,
            capture_output=True,
            env=run_env,
            cwd=cwd,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise InstallerError(f"Command not found: {cmd[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise InstallerError(f"Command timed out after {timeout}s: {redact(' '.join(cmd))}") from exc
    if result.stdout and log_output:
        log_only(result.stdout.rstrip())
    if result.stderr:
        log_only(result.stderr.rstrip())
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()[-15:]
        raise InstallerError(
            f"Command failed (exit {result.returncode}): {redact(' '.join(cmd))}\n" + redact("\n".join(detail))
        )
    return result


def run_stream(cmd, *, env=None, cwd=None):
    """Run a command and show its output live (used for long deploy steps)."""
    exe = shutil.which(cmd[0]) or cmd[0]
    log_only("$ " + " ".join(cmd))
    run_env = None
    if env:
        run_env = dict(os.environ)
        run_env.update(env)
    proc = subprocess.Popen(
        [exe] + list(cmd[1:]),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=run_env,
        cwd=cwd,
        encoding="utf-8",
        errors="replace",
    )
    tail = []
    for line in proc.stdout:
        line = line.rstrip()
        tail = (tail + [line])[-15:]
        _emit("  ", "2", line)
    proc.wait()
    if proc.returncode != 0:
        raise InstallerError(
            f"Command failed (exit {proc.returncode}): {redact(' '.join(cmd))}\n" + redact("\n".join(tail))
        )


@contextlib.contextmanager
def secret_tempfile(content, suffix=""):
    """Write sensitive content to an owner-only temp file that is always deleted."""
    directory = tempfile.mkdtemp(prefix="copilot-")
    path = os.path.join(directory, "data" + suffix)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        yield path
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def write_private(path, content):
    """Write a file readable only by the current user."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    if os.name == "nt":
        user = os.environ.get("USERNAME")
        if user:
            subprocess.run(
                ["icacls", path, "/inheritance:r", "/grant:r", f"{user}:F"],
                capture_output=True,
            )
