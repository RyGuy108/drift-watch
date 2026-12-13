"""Classify the difference between two shapes or two UI trees.

cosmetic  values or visible text changed, structure did not
additive  something new appeared; old readers keep working
breaking  something a reader may rely on was removed, renamed, retyped,
          moved, or became optional or nullable
"""

from dataclasses import dataclass, asdict

from .shape import _types

LEVEL = {"same": 0, "cosmetic": 1, "additive": 2, "breaking": 3}


@dataclass
class Change:
    path: str
    level: str
    what: str

    def as_dict(self):
        return asdict(self)


def verdict(changes, cosmetic=False):
    if not changes:
        return "cosmetic" if cosmetic else "same"
    return max((c.level for c in changes), key=LEVEL.get)


def diff_shapes(old, new, path="$"):
    out = []
    to, tn = _types(old), _types(new)
    if to != tn:
        if tn > to:
            added = ", ".join(sorted(tn - to))
            out.append(Change(path, "breaking", f"can now also be {added}"))
        elif to == {"integer"} and tn == {"number"}:
            out.append(Change(path, "breaking", "integer became number"))
        elif tn < to:
            out.append(Change(path, "additive", f"no longer {', '.join(sorted(to - tn))}"))
        else:
            out.append(Change(path, "breaking",
                              f"type changed from {'/'.join(sorted(to))} to {'/'.join(sorted(tn))}"))
            return out
    if old.get("format") != new.get("format") and to == tn == {"string"}:
        if old.get("format"):
            out.append(Change(path, "breaking",
                              f"format changed from {old['format']} to {new.get('format') or 'plain text'}"))
    if "keys" in old or "keys" in new:
        ok, nk = old.get("keys", {}), new.get("keys", {})
        oreq, nreq = set(old.get("required", [])), set(new.get("required", []))
        for k in sorted(set(ok) | set(nk)):
            sub = f"{path}.{k}"
            if k not in nk:
                hint = _renamed(k, ok[k], {x: nk[x] for x in nk if x not in ok})
                out.append(Change(sub, "breaking", "removed" + (f" (renamed to {hint}?)" if hint else "")))
            elif k not in ok:
                out.append(Change(sub, "additive", "added" + ("" if k in nreq else " (optional)")))
            else:
                if k in oreq and k not in nreq:
                    out.append(Change(sub, "breaking", "is now sometimes missing"))
                elif k not in oreq and k in nreq:
                    out.append(Change(sub, "additive", "is now always present"))
                out += diff_shapes(ok[k], nk[k], sub)
    if "items" in old and "items" in new:
        out += diff_shapes(old["items"], new["items"], path + "[]")
    elif "items" in new and "items" not in old and "array" in to:
        out.append(Change(path + "[]", "additive", "items seen for the first time"))
    return out


def _renamed(key, s, added):
    same = [k for k, v in added.items() if v == s]
    return same[0] if len(same) == 1 else None


# ---------- UI and accessibility trees ----------

ID_KEYS = ("id", "identifier", "AXIdentifier", "automationId", "testId", "data-testid")
TEXT_KEYS = ("name", "title", "label", "value", "description", "text", "placeholder")


def _role(node):
    return node.get("role") or node.get("type") or "node"


def _id(node):
    for k in ID_KEYS:
        if node.get(k):
            return str(node[k])
    return None


def _key(node):
    i = _id(node)
    return f"{_role(node)}#{i}" if i else f"{_role(node)}[]"


def flatten(tree):
    """Map every node to a path of roles, with ids where the app gives them.

    Siblings without an id are merged into one path, like AXRow[], so a list
    with five rows today and six tomorrow has the same structure. Text never
    enters the path, so a renamed button is cosmetic while a removed one is
    breaking.
    """
    out = {}

    def walk(node, path):
        out.setdefault(path, node)
        for kid in node.get("children") or []:
            walk(kid, f"{path}/{_key(kid)}")

    walk(tree, "/" + _key(tree).replace("[]", ""))
    return out


def _last(path):
    return path.rsplit("/", 1)[-1]


def _flags(path, a, b):
    out = []
    for k in ("enabled", "focusable", "editable", "hidden"):
        if k in a and a.get(k) != b.get(k):
            worse = (k == "hidden" and b.get(k)) or (k != "hidden" and not b.get(k))
            out.append(Change(path, "breaking" if worse else "additive",
                              f"{k} changed from {a.get(k)} to {b.get(k)}"))
    return out


def diff_trees(old, new):
    fo, fn = flatten(old), flatten(new)
    gone, came = set(fo) - set(fn), set(fn) - set(fo)
    by_id = {}
    for p in fn:
        if "#" in _last(p):
            by_id.setdefault(_last(p).split("#", 1)[1], []).append(p)
    out, moved_to = [], set()
    for p in sorted(gone):
        if any(p.startswith(q + "/") for q in gone):
            continue  # report only the top of a removed subtree
        last = _last(p)
        role = last.split("#")[0]
        where = [q for q in by_id.get(last.split("#", 1)[1], []) if q in came] if "#" in last else []
        if len(where) == 1:
            dest = where[0]
            new_role = _last(dest).split("#")[0]
            what = f"moved to {dest}" if new_role == role else                 f"became {new_role}" + ("" if dest.rsplit("/", 1)[0] == p.rsplit("/", 1)[0] else f" at {dest}")
            out.append(Change(p, "breaking", what))
            out += _flags(dest, fo[p], fn[dest])
            moved_to.add(dest)
        else:
            out.append(Change(p, "breaking", "removed"))
    for p in sorted(came):
        if p in moved_to or any(p.startswith(q + "/") for q in moved_to | came if q != p):
            continue
        out.append(Change(p, "additive", "added"))
    text_changed = []
    for p in sorted(set(fo) & set(fn)):
        a, b = fo[p], fn[p]
        out += _flags(p, a, b)
        if any(a.get(k) != b.get(k) for k in TEXT_KEYS):
            text_changed.append(p)
    return out, text_changed


# ---------- which changes matter to a given reader ----------

def _glob(pattern):
    import re
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out + "$")


def touches(change_path, required):
    """True when a change at change_path affects a reader of the JSON path `required`.

    $.slots removed affects a reader of $.slots[].time, and a change at
    $.slots[].time affects a reader of $.slots.
    """
    a, b = change_path, required
    return a == b or any(b.startswith(a + sep) or a.startswith(b + sep) for sep in (".", "["))


def selectors_found(tree, selectors):
    """For each tree selector (a glob over node paths, ** for any depth), the nodes it matches."""
    paths = list(flatten(tree))
    hits = lambda rx: [p for p in paths if rx.match(p) or rx.match(p.replace("[]", ""))]
    return {s: hits(_glob(s)) for s in selectors}
