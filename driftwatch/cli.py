"""drift-watch: notice when an API response or an app's UI changes structure."""

import argparse
import json
import os
import sys

from . import __version__, diff, report, shape as shp, watch as w
from .check import _missing_selectors, tree_structure
from .scrub import scrub
from .store import Store


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _store(cfg, override):
    path = override or os.path.join(cfg["_dir"], cfg.get("store", "drift.db"))
    return Store(path)


def _print_changes(changes, affecting=()):
    for c in changes:
        mark = "!" if c.path in affecting else " "
        print(f" {mark} {c.level:<9} {c.path}  {c.what}")


def cmd_shape(a):
    data = scrub(_load(a.file))
    s = tree_structure(data) if a.tree else shp.shape(data)
    if a.paths and not a.tree:
        print("\n".join(shp.paths(s)))
    else:
        print(json.dumps(s, indent=2))
    print(f"fingerprint {shp.fingerprint(s)}", file=sys.stderr)
    return 0


def cmd_diff(a):
    old, new = scrub(_load(a.old)), scrub(_load(a.new))
    if a.tree:
        changes, text = diff.diff_trees(old, new)
        missing = _missing_selectors(new, a.requires)
        affecting = [c.path for c in changes if c.level == "breaking"] if not a.requires else []
    else:
        changes = diff.diff_shapes(shp.shape(old), shp.shape(new))
        text, missing = [], []
        affecting = [c.path for c in changes if c.level == "breaking" and
                     (not a.requires or any(diff.touches(c.path, r) for r in a.requires))]
    verdict = diff.verdict(changes, cosmetic=bool(text) or old != new)
    if a.format == "json":
        print(json.dumps({"verdict": verdict, "changes": [c.as_dict() for c in changes],
                          "affecting": affecting, "missing": missing, "text_changed": text}, indent=2))
    else:
        print(f"verdict: {verdict}")
        _print_changes(changes, affecting)
        for m in missing:
            print(f" ! missing   no usable match for {m}")
        if text:
            print(f"   cosmetic  text changed on {len(text)} node(s)")
        if a.requires:
            print("broken for this reader" if affecting or missing else "safe for this reader")
    return 1 if affecting or missing else 0


def cmd_check(a):
    cfg = w.load_config(a.config)
    store = _store(cfg, a.db)
    results = w.run_once(store, cfg, set(a.target) if a.target else None,
                         log=lambda s: print(s, file=sys.stderr))
    for r in results:
        line = f"{r['target']:<22} {r['status']:<8}"
        if r.get("error"):
            line += f" {r['error']}"
        elif r.get("verdict"):
            line += f" ({r['verdict']})"
        if r.get("accepted"):
            line += " accepted as new baseline"
        print(line)
        if r.get("changes") and a.verbose:
            from .diff import Change
            _print_changes([Change(**c) for c in r["changes"]], r.get("affecting", []))
        for m in r.get("missing", []):
            print(f"   nothing matches {m}")
    return 1 if any(r["status"] in ("broken", "failing") for r in results) else 0


def cmd_watch(a):
    cfg = w.load_config(a.config)
    store = _store(cfg, a.db)
    print(f"watching {len(cfg['targets'])} target(s); Ctrl-C to stop", file=sys.stderr)
    try:
        w.watch(store, cfg, log=lambda s: print(s, file=sys.stderr))
    except KeyboardInterrupt:
        pass
    return 0


def cmd_status(a):
    cfg = w.load_config(a.config)
    store = _store(cfg, a.db)
    if a.html:
        with open(a.html, "w", encoding="utf-8") as f:
            f.write(report.page(store, cfg))
        print(f"wrote {a.html}")
    else:
        print(report.text(store, cfg))
    return 0


def cmd_accept(a):
    cfg = w.load_config(a.config)
    store = _store(cfg, a.db)
    last = store.last_check(a.target)
    if not last or not last.get("fp"):
        print(f"drift-watch: no successful check for {a.target} yet", file=sys.stderr)
        return 2
    store.set_baseline(a.target, last["fp"], "accepted by hand")
    print(f"{a.target}: baseline is now {last['fp']}")
    return 0


def cmd_scrub(a):
    counts = {}
    print(json.dumps(scrub(_load(a.file), counts), indent=2))
    print("removed: " + (", ".join(f"{v} {k}" for k, v in sorted(counts.items())) or "nothing"),
          file=sys.stderr)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="drift-watch", description=__doc__)
    ap.add_argument("--version", action="version", version=f"drift-watch {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("shape", help="print the structure of a JSON file")
    p.add_argument("file")
    p.add_argument("--tree", action="store_true", help="treat it as a UI tree")
    p.add_argument("--paths", action="store_true", help="list field paths only")
    p.set_defaults(fn=cmd_shape)

    p = sub.add_parser("diff", help="classify the change between two files")
    p.add_argument("old")
    p.add_argument("new")
    p.add_argument("--tree", action="store_true")
    p.add_argument("--requires", action="append", default=[],
                   help="a path or selector the reader depends on (repeatable)")
    p.add_argument("--format", default="text", choices=["text", "json"])
    p.set_defaults(fn=cmd_diff)

    for name, fn, helptext in (("check", cmd_check, "check every target once"),
                               ("watch", cmd_watch, "check targets on their schedules"),
                               ("status", cmd_status, "show the status of each target")):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("config")
        p.add_argument("--db")
        if name == "check":
            p.add_argument("--target", action="append")
            p.add_argument("-v", "--verbose", action="store_true")
        if name == "status":
            p.add_argument("--html")
        p.set_defaults(fn=fn)

    p = sub.add_parser("accept", help="make the latest structure the baseline")
    p.add_argument("config")
    p.add_argument("target")
    p.add_argument("--db")
    p.set_defaults(fn=cmd_accept)

    p = sub.add_parser("scrub", help="print a JSON file with secrets removed")
    p.add_argument("file")
    p.set_defaults(fn=cmd_scrub)

    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (OSError, ValueError) as e:
        print(f"drift-watch: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
