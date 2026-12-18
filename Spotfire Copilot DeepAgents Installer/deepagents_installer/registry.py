"""Container registry access checks (Docker Registry HTTP API v2, no docker needed)."""

import base64
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request

_ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)


def _open(url, headers, method="GET"):
    request = urllib.request.Request(url, headers=headers, method=method)
    return urllib.request.urlopen(request, timeout=20, context=ssl.create_default_context())


def _basic(username, password):
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return f"Basic {token}"


def manifest_exists(server, repository, reference, username=None, password=None):
    """Return (ok, detail) for <server>/<repository>:<reference>."""
    url = f"https://{server}/v2/{repository}/manifests/{reference}"
    headers = {"Accept": _ACCEPT}
    try:
        with _open(url, headers, "HEAD"):
            return True, "found"
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False, "not found (check the tag / version)"
        if exc.code != 401:
            return False, f"HTTP {exc.code}"
        challenge = exc.headers.get("WWW-Authenticate", "")
    except (urllib.error.URLError, OSError) as exc:
        return False, f"registry unreachable: {getattr(exc, 'reason', exc)}"

    if challenge.lower().startswith("basic"):
        if not username:
            return False, "registry requires credentials (REGISTRY_USERNAME / REGISTRY_PASSWORD)"
        headers["Authorization"] = _basic(username, password)
    else:
        params = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
        realm = params.pop("realm", None)
        if not realm:
            return False, "unexpected registry authentication challenge"
        params.setdefault("scope", f"repository:{repository}:pull")
        token_url = realm + "?" + urllib.parse.urlencode(params)
        token_headers = {"Authorization": _basic(username, password)} if username else {}
        try:
            with _open(token_url, token_headers) as response:
                payload = json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            return False, f"registry login failed (HTTP {exc.code}) - check REGISTRY_USERNAME / REGISTRY_PASSWORD"
        except (urllib.error.URLError, OSError) as exc:
            return False, f"registry token service unreachable: {getattr(exc, 'reason', exc)}"
        token = payload.get("token") or payload.get("access_token")
        if not token:
            return False, "registry did not issue a pull token"
        headers["Authorization"] = f"Bearer {token}"

    try:
        with _open(url, headers, "HEAD"):
            return True, "found"
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False, "not found (check the tag / version)"
        if exc.code in (401, 403):
            return False, "access denied - check REGISTRY_USERNAME / REGISTRY_PASSWORD"
        return False, f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError) as exc:
        return False, f"registry unreachable: {getattr(exc, 'reason', exc)}"


def check_image(cfg, report):
    ok, detail = manifest_exists(
        cfg.get("REGISTRY_SERVER"),
        cfg.get("IMAGE_REPOSITORY"),
        cfg.get("IMAGE_TAG"),
        cfg.get("REGISTRY_USERNAME"),
        cfg.get("REGISTRY_PASSWORD"),
    )
    if not ok:
        report.error(f"Image {cfg.image}: {detail}")
    return ok
