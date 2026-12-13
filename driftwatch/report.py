"""A status page per target: text for the terminal, HTML to publish."""

import html
import time


def rows(store, cfg=None):
    ids = [t["id"] for t in cfg["targets"]] if cfg else store.targets()
    out = []
    for tid in ids:
        last = store.last_check(tid)
        out.append({
            "target": tid,
            "status": last["status"] if last else "unchecked",
            "since": store.status_since(tid),
            "checked": last["at"] if last else None,
            "versions": len(store.versions(tid)),
            "baseline": store.baseline(tid),
            "summary": _summary(last["detail"]) if last else "",
        })
    return out


def _summary(d):
    if d.get("error"):
        return d["error"]
    bits = []
    if d.get("affecting"):
        bits.append("affected: " + ", ".join(d["affecting"][:3]))
    if d.get("missing"):
        bits.append("not usable: " + ", ".join(d["missing"][:3]))
    if not bits and d.get("changes"):
        bits.append(f"{len(d['changes'])} change(s), {d.get('verdict')}")
    if d.get("accepted"):
        bits.append("accepted as new baseline")
    return "; ".join(bits)


def _ago(ts, now):
    if ts is None:
        return "-"
    s = int(now - ts)
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if s >= n:
            return f"{s // n}{unit} ago"
    return f"{s}s ago"


def text(store, cfg=None, now=None):
    now = now or time.time()
    lines = [f"{'target':<22} {'status':<10} {'since':<10} {'versions':>8}  detail"]
    for r in rows(store, cfg):
        lines.append(f"{r['target']:<22} {r['status']:<10} {_ago(r['since'], now):<10} "
                     f"{r['versions']:>8}  {r['summary']}")
    return "\n".join(lines)


COLORS = {"ok": "#1a7f37", "changed": "#9a6700", "broken": "#cf222e", "failing": "#8250df",
          "unchecked": "#6e7781"}


def page(store, cfg=None, now=None, title="drift-watch status"):
    now = now or time.time()
    trs = []
    for r in rows(store, cfg):
        trs.append(
            f"<tr><td>{html.escape(r['target'])}</td>"
            f"<td><span class=dot style='background:{COLORS[r['status']]}'></span>{r['status']}</td>"
            f"<td>{_ago(r['since'], now)}</td><td>{_ago(r['checked'], now)}</td>"
            f"<td>{r['versions']}</td><td>{html.escape(r['summary'])}</td></tr>")
    stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(now))
    return f"""<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>
<style>body{{font:14px system-ui,sans-serif;margin:2rem;color:#1f2328}}table{{border-collapse:collapse}}
td,th{{padding:.4rem .8rem;border-bottom:1px solid #d0d7de;text-align:left}}
.dot{{display:inline-block;width:.7rem;height:.7rem;border-radius:50%;margin-right:.4rem}}</style>
<h1>{html.escape(title)}</h1><p>Updated {stamp}</p>
<table><tr><th>Target</th><th>Status</th><th>Since</th><th>Checked</th><th>Versions</th><th>Detail</th></tr>
{''.join(trs)}</table>
"""
