"""Run checks on a schedule, one interval per target, and alert on status changes."""

import json
import os
import re
import sys
import time

from . import alert
from .check import check_target

UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def interval(text):
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhd])\s*", str(text))
    if not m:
        raise ValueError(f"bad interval {text!r}; use 30s, 15m, 1h or 1d")
    return float(m.group(1)) * UNITS[m.group(2)]


def load_config(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    seen = set()
    for t in cfg.get("targets", []):
        if "id" not in t:
            raise ValueError("every target needs an id")
        if t["id"] in seen:
            raise ValueError(f"duplicate target id {t['id']}")
        seen.add(t["id"])
        if t.get("kind", "json") not in ("json", "tree"):
            raise ValueError(f"{t['id']}: kind must be json or tree")
        interval(t.get("every", cfg.get("every", "15m")))
    cfg["_dir"] = os.path.dirname(os.path.abspath(path))
    return cfg


def run_once(store, cfg, targets=None, now=None, fetcher=None, notify=None, log=None):
    results = []
    hook = cfg.get("webhook")
    if isinstance(hook, str) and hook.startswith("env:"):
        hook = os.environ.get(hook[4:])
    for t in cfg["targets"]:
        if targets and t["id"] not in targets:
            continue
        prev = store.last_check(t["id"])
        res = check_target(store, t, cfg["_dir"], now, fetcher)
        previous = prev["status"] if prev else None
        if alert.should_alert(res, previous):
            text = alert.message(res, previous)
            if notify:
                notify(res, previous)
            elif hook:
                try:
                    alert.post(hook, res, previous)
                except Exception as e:  # an alert failure must not stop the watcher
                    print(f"drift-watch: webhook failed: {e}", file=sys.stderr)
            if log:
                log(f"ALERT {text}")
        results.append(res)
    return results


def watch(store, cfg, clock=time.time, sleep=time.sleep, loops=None, **kw):
    """Check each target when it is due. loops limits iterations (for tests)."""
    due = {t["id"]: clock() for t in cfg["targets"]}
    every = {t["id"]: interval(t.get("every", cfg.get("every", "15m"))) for t in cfg["targets"]}
    n = 0
    while loops is None or n < loops:
        now = clock()
        ready = [tid for tid, at in due.items() if at <= now]
        if ready:
            run_once(store, cfg, set(ready), now, **kw)
            for tid in ready:
                due[tid] = now + every[tid]
        n += 1
        sleep(max(0.5, min(due.values()) - clock()))
    return due
