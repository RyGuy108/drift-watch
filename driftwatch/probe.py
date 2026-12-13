"""Fetch what a target returns: an HTTP response, a file or a command's output."""

import json
import os
import subprocess
import urllib.error
import urllib.request


class ProbeError(Exception):
    pass


def _resolve(value):
    """"env:NAME" reads an environment variable, so secrets stay out of config files."""
    if isinstance(value, str) and value.startswith("env:"):
        name = value[4:]
        if name not in os.environ:
            raise ProbeError(f"environment variable {name} is not set")
        return os.environ[name]
    return value


def fetch(target, base_dir="."):
    if "url" in target:
        return _http(target)
    if "file" in target:
        path = os.path.join(base_dir, target["file"])
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError) as e:
            raise ProbeError(f"can't read {target['file']}: {e}")
    if "command" in target:
        try:
            res = subprocess.run(target["command"], capture_output=True, text=True,
                                 timeout=target.get("timeout", 60), cwd=base_dir)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ProbeError(f"command failed: {e}")
        if res.returncode != 0:
            raise ProbeError(f"command exited {res.returncode}: {res.stderr.strip()[:200]}")
        try:
            return json.loads(res.stdout)
        except ValueError:
            raise ProbeError("command output is not JSON")
    raise ProbeError("target needs a url, file or command")


def _http(target):
    headers = {k: _resolve(v) for k, v in target.get("headers", {}).items()}
    body = target.get("body")
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers.setdefault("Content-Type", "application/json")
    headers.setdefault("Accept", "application/json")
    headers.setdefault("User-Agent", "drift-watch")
    req = urllib.request.Request(_resolve(target["url"]), data=data, headers=headers,
                                 method=target.get("method", "POST" if data else "GET"))
    want = target.get("expect_status", 200)
    try:
        with urllib.request.urlopen(req, timeout=target.get("timeout", 20)) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    except (urllib.error.URLError, OSError) as e:
        raise ProbeError(f"request failed: {getattr(e, 'reason', e)}")
    if status != want:
        raise ProbeError(f"HTTP {status}, expected {want}")
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        raise ProbeError("response is not JSON")
