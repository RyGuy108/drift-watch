"""One check of one target: fetch, scrub, fingerprint, compare with the baseline.

Statuses, from best to worst:

  ok       structure matches the baseline (values may differ)
  changed  structure changed, but nothing this target depends on
  broken   something the target depends on was removed, retyped or moved
  failing  the target could not be fetched at all
"""

import hashlib

from . import diff, probe, shape as shp
from .scrub import scrub

ORDER = {"ok": 0, "changed": 1, "broken": 2, "failing": 3}


def tree_structure(tree):
    """What a tree fingerprint covers: node paths and interaction flags, never text."""
    flags = ("enabled", "focusable", "editable", "hidden")
    return [[p, {k: n[k] for k in flags if k in n}] for p, n in sorted(diff.flatten(tree).items())]


def _hash(obj):
    return hashlib.sha256(shp.canonical(obj).encode()).hexdigest()[:16]


def check_target(store, target, base_dir=".", now=None, fetcher=None):
    tid = target["id"]
    kind = target.get("kind", "json")
    requires = target.get("requires", [])
    try:
        payload = (fetcher or probe.fetch)(target, base_dir)
    except probe.ProbeError as e:
        res = {"target": tid, "status": "failing", "verdict": None, "changes": [], "error": str(e)}
        store.record(tid, "failing", None, None, None, res, now)
        return res

    counts = {}
    clean = scrub(payload, counts)
    if kind == "tree":
        structure, keep = tree_structure(clean), clean
    else:
        structure = shp.shape(clean)
        keep = structure
    fp = _hash(structure)
    value_hash = _hash(clean)
    store.save_version(tid, fp, kind, keep, clean, now)

    base_fp = store.baseline(tid)
    res = {"target": tid, "fp": fp, "baseline": base_fp, "changes": [], "scrubbed": counts}
    if base_fp is None:
        store.set_baseline(tid, fp, "first check", now)
        res.update(status="ok", verdict="new", baseline=fp)
        missing = _missing_selectors(clean, requires) if kind == "tree" else []
        if missing:
            res.update(status="broken", missing=missing)
        store.record(tid, res["status"], "new", fp, value_hash, res, now)
        return res

    last = store.last_check(tid)
    if fp == base_fp:
        cosmetic = bool(last and last.get("value_hash") and last["value_hash"] != value_hash)
        res.update(status="ok", verdict="cosmetic" if cosmetic else "same")
        missing = _missing_selectors(clean, requires) if kind == "tree" else []
        if missing:
            res.update(status="broken", missing=missing)
        store.record(tid, res["status"], res["verdict"], fp, value_hash, res, now)
        return res

    old = store.version(tid, base_fp)["structure"]
    if kind == "tree":
        changes, _text = diff.diff_trees(old, clean)
        missing = _missing_selectors(clean, requires)
        affecting = [c for c in changes if c.level == "breaking"] if not requires else []
        status = "broken" if missing or affecting else "changed"
        res["missing"] = missing
    else:
        changes = diff.diff_shapes(old, structure)
        breaking = [c for c in changes if c.level == "breaking"]
        affecting = [c for c in breaking if not requires or any(diff.touches(c.path, r) for r in requires)]
        status = "broken" if affecting else "changed"
    verdict = diff.verdict(changes)
    res.update(status=status, verdict=verdict, changes=[c.as_dict() for c in changes],
               affecting=[c.path for c in affecting])
    if verdict in target.get("auto_accept", ["additive"]) and status != "broken":
        store.set_baseline(tid, fp, f"auto-accepted ({verdict})", now)
        res.update(status="ok", accepted=True)
    store.record(tid, res["status"], verdict, fp, value_hash, res, now)
    return res


def _missing_selectors(tree, selectors):
    """Selectors that match nothing, or only nodes that are hidden or disabled."""
    nodes = diff.flatten(tree)
    out = []
    for sel, hits in diff.selectors_found(tree, selectors).items():
        if not hits:
            out.append(sel)
        elif all(nodes[p].get("hidden") or nodes[p].get("enabled") is False for p in hits):
            out.append(f"{sel} (disabled or hidden)")
    return out
