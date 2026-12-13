"""Tell someone when a target's status changes (not on every check)."""

import json
import urllib.request


def message(res, previous):
    t, s = res["target"], res["status"]
    if s == "failing":
        return f"{t} is failing: {res.get('error')}"
    if s == "broken":
        parts = [f"{c['path']} {c['what']}" for c in res.get("changes", [])
                 if c["path"] in res.get("affecting", [])]
        parts += [f"nothing matches {m}" for m in res.get("missing", [])]
        return f"{t} is broken: " + "; ".join(parts[:5])
    if s == "changed":
        n = len(res.get("changes", []))
        return f"{t} changed structure ({n} change{'s' if n != 1 else ''}), nothing it relies on"
    return f"{t} is back to ok" + (f" (was {previous})" if previous else "")


def should_alert(res, previous):
    return previous is not None and res["status"] != previous or \
        previous is None and res["status"] in ("broken", "failing")


def post(url, res, previous, timeout=10):
    body = {"text": message(res, previous), "target": res["target"], "status": res["status"],
            "previous": previous, "changes": res.get("changes", [])[:20]}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "drift-watch"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status
