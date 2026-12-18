"""HTTP / TCP checks used before and after deployment."""

import json
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

PASS, FAIL, WARN, SKIP = "PASS", "FAIL", "WARN", "SKIP"


class Check:
    def __init__(self, name, status, detail=""):
        self.name = name
        self.status = status
        self.detail = detail


def _request(url, data=None, timeout=10):
    request = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    if data:
        request.add_header("Content-Type", "application/x-www-form-urlencoded")
    context = ssl.create_default_context()
    with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
        return response.status, response.read(65536)


def wait_http(url, timeout=300, interval=5):
    """Poll url until it answers 2xx. Returns (ok, detail)."""
    deadline = time.time() + timeout
    last = ""
    while True:
        try:
            status, _ = _request(url)
            if 200 <= status < 300:
                return True, f"HTTP {status}"
            last = f"HTTP {status}"
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
        except (urllib.error.URLError, OSError) as exc:
            last = str(getattr(exc, "reason", exc))
        if time.time() >= deadline:
            return False, f"{url} not healthy after {timeout}s ({last})"
        time.sleep(interval)


def http_check(name, url, timeout=300):
    ok, detail = wait_http(url, timeout=timeout)
    return Check(name, PASS if ok else FAIL, f"{url} -> {detail}" if ok else detail)


def oauth_check(base_url, client_id, client_secret):
    name = "OAuth2 client token (Orchestrator /client/token)"
    if not client_id or not client_secret:
        return Check(name, SKIP, "plaintext client secret not available on this machine")
    body = urllib.parse.urlencode(
        {"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret}
    ).encode()
    try:
        status, payload = _request(base_url.rstrip("/") + "/client/token", data=body, timeout=20)
        token = json.loads(payload or b"{}").get("access_token")
        if status == 200 and token:
            return Check(name, PASS, "access token issued")
        return Check(name, FAIL, f"HTTP {status}, no access token")
    except urllib.error.HTTPError as exc:
        return Check(name, FAIL, f"HTTP {exc.code}: client credentials rejected")
    except (urllib.error.URLError, OSError) as exc:
        return Check(name, FAIL, str(getattr(exc, "reason", exc)))


def admin_login_check(admin_url, password):
    name = "Admin Console login (admin)"
    if not password:
        return Check(name, SKIP, "plaintext admin password not available on this machine")
    body = urllib.parse.urlencode({"username": "admin", "password": password}).encode()
    try:
        status, payload = _request(admin_url.rstrip("/") + "/login", data=body, timeout=20)
        if status == 200 and b"token" in payload:
            return Check(name, PASS, "signed in; Admin Console reads the shared database")
        return Check(name, FAIL, f"HTTP {status}")
    except urllib.error.HTTPError as exc:
        detail = "wrong password or admin user not seeded" if exc.code in (400, 401) else f"HTTP {exc.code}"
        return Check(name, FAIL, detail)
    except (urllib.error.URLError, OSError) as exc:
        return Check(name, FAIL, str(getattr(exc, "reason", exc)))


def tcp_reachable(host, port, timeout=5):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True, ""
    except OSError as exc:
        return False, str(exc)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
