"""The structure of a JSON value, without its data.

shape({"id": 7, "tags": ["a"], "at": "2026-12-12T10:00:00Z"}) gives

  {"type": "object", "keys": {
      "id":   {"type": "integer"},
      "tags": {"type": "array", "items": {"type": "string"}},
      "at":   {"type": "string", "format": "datetime"}},
   "required": ["at", "id", "tags"]}

Two responses with different values but the same shape get the same
fingerprint, so a watcher stores a new version only when structure changes.
"""

import hashlib
import json
import re

FORMATS = [
    ("datetime", re.compile(r"^\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)?$")),
    ("date", re.compile(r"^\d{4}-\d\d-\d\d$")),
    ("uuid", re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)),
    ("url", re.compile(r"^https?://\S+$")),
    ("email", re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)),
    ("numeric", re.compile(r"^-?\d+(\.\d+)?$")),
]


def _type(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    raise TypeError(f"not a JSON value: {type(v).__name__}")


def shape(v):
    t = _type(v)
    if t == "object":
        return {"type": "object", "keys": {k: shape(x) for k, x in v.items()},
                "required": sorted(v)}
    if t == "array":
        out = {"type": "array"}
        if v:
            items = shape(v[0])
            for x in v[1:]:
                items = merge(items, shape(x))
            out["items"] = items
        return out
    if t == "string":
        for name, pat in FORMATS:
            if pat.match(v):
                return {"type": "string", "format": name}
    return {"type": t}


def _types(s):
    return set(s["type"]) if isinstance(s["type"], list) else {s["type"]}


def merge(a, b):
    """The shape that covers both a and b (used for array items and repeated samples)."""
    if a == b:
        return a
    ta, tb = _types(a), _types(b)
    if ta == {"integer"} and tb == {"number"} or ta == {"number"} and tb == {"integer"}:
        return {"type": "number"}
    if ta == tb == {"object"}:
        keys = {}
        for k in sorted(set(a["keys"]) | set(b["keys"])):
            if k in a["keys"] and k in b["keys"]:
                keys[k] = merge(a["keys"][k], b["keys"][k])
            else:
                keys[k] = a["keys"].get(k) or b["keys"][k]
        return {"type": "object", "keys": keys,
                "required": sorted(set(a.get("required", [])) & set(b.get("required", [])))}
    if ta == tb == {"array"}:
        out = {"type": "array"}
        if "items" in a and "items" in b:
            out["items"] = merge(a["items"], b["items"])
        elif "items" in a or "items" in b:
            out["items"] = a.get("items") or b["items"]
        return out
    if ta == tb == {"string"}:
        return {"type": "string"}  # formats differ: drop the format
    # a union, e.g. string or null; keep the richer branch for objects and arrays
    out = {"type": sorted(ta | tb)}
    for s in (a, b):
        for k in ("keys", "required", "items"):
            if k in s and k not in out:
                out[k] = s[k]
    return out


def canonical(s):
    return json.dumps(s, sort_keys=True, separators=(",", ":"))


def fingerprint(s):
    return hashlib.sha256(canonical(s).encode()).hexdigest()[:16]


def paths(s, prefix="$"):
    """Every field path in a shape, like $.slots[].time."""
    yield prefix
    if "keys" in s:
        for k, sub in s["keys"].items():
            yield from paths(sub, f"{prefix}.{k}")
    if "items" in s:
        yield from paths(s["items"], prefix + "[]")
