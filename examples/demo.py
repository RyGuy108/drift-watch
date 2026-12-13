"""Shows a full cycle offline: baseline, then each target changes.

Each target reads a file in a temporary folder. The script copies the v1
files in, runs a check, copies v2 over them, runs another check, and prints
the status table.
"""

import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from driftwatch import report, watch  # noqa: E402
from driftwatch.store import Store  # noqa: E402

TARGETS = [
    {"id": "book-table", "file": "book.json", "src": "agentweb/availability_{}.json",
     "requires": ["$.slots[].start", "$.slots[].hold_token"]},
    {"id": "book-table-v2-reader", "file": "book.json", "src": None,
     "requires": ["$.slots[].hold_token", "$.party_size"]},
    {"id": "mail-reply", "kind": "tree", "file": "mail.json", "src": "opsis/mail_{}.json",
     "requires": ["**/AXTextArea#reply-body", "**/AXButton#send"]},
    {"id": "mail-search", "kind": "tree", "file": "mail.json", "src": None,
     "requires": ["**/AXTextField#search"]},
    {"id": "linear-issues", "file": "linear.json", "src": "opsis/linear_issues_{}.json",
     "requires": ["$.data.issues.nodes[].identifier"]},
]


def main():
    tmp = tempfile.mkdtemp(prefix="drift-demo-")
    try:
        cfg = {"_dir": tmp, "targets": [{k: v for k, v in t.items() if k != "src"} for t in TARGETS]}
        store = Store(os.path.join(tmp, "drift.db"))
        alerts = []
        notify = lambda res, prev: alerts.append(f"{res['target']}: {prev} -> {res['status']}")
        for version, now in (("v1", 1_000_000.0), ("v2", 1_000_900.0)):
            for t in TARGETS:
                if t["src"]:
                    shutil.copy(os.path.join(HERE, t["src"].format(version)), os.path.join(tmp, t["file"]))
            watch.run_once(store, cfg, now=now, notify=notify)
        print(report.text(store, cfg, now=1_000_960.0))
        print("\nalerts sent:")
        print("\n".join("  " + a for a in alerts) or "  none")
        last = store.last_check("book-table")["detail"]
        print("\nbook-table changes:")
        for c in last["changes"]:
            mark = "!" if c["path"] in last["affecting"] else " "
            print(f" {mark} {c['level']:<9} {c['path']}  {c['what']}")
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
