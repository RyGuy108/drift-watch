import unittest

from driftwatch import diff
from driftwatch.shape import fingerprint, merge, paths, shape


def changes(old, new, **kw):
    return {(c.path, c.level) for c in diff.diff_shapes(shape(old), shape(new))}


class ShapeTests(unittest.TestCase):
    def test_values_do_not_change_fingerprint(self):
        a = {"id": 1, "name": "x", "at": "2026-12-12T10:00:00Z", "tags": ["a", "b"]}
        b = {"tags": ["z"], "at": "2027-01-01T00:00:00Z", "name": "y", "id": 99}
        self.assertEqual(fingerprint(shape(a)), fingerprint(shape(b)))

    def test_formats(self):
        s = shape({"d": "2026-12-12", "u": "https://x.io/a", "id": "9b2e7c1a-55aa-4e0c-8f3d-6a1b2c3d4e5f",
                   "t": "hello"})
        fmt = {k: v.get("format") for k, v in s["keys"].items()}
        self.assertEqual(fmt, {"d": "date", "u": "url", "id": "uuid", "t": None})

    def test_array_items_merge(self):
        s = shape([{"a": 1, "b": "x"}, {"a": 2.5}, {"a": 3, "b": None}])
        item = s["items"]
        self.assertEqual(item["keys"]["a"], {"type": "number"})
        self.assertEqual(item["keys"]["b"]["type"], ["null", "string"])
        self.assertEqual(item["required"], ["a"])

    def test_merge_is_symmetric_enough(self):
        a, b = shape({"x": 1}), shape({"y": "s"})
        self.assertEqual(merge(a, b), merge(b, a))

    def test_paths(self):
        self.assertEqual(list(paths(shape({"s": [{"t": 1}]}))), ["$", "$.s", "$.s[]", "$.s[].t"])


class ShapeDiffTests(unittest.TestCase):
    def test_same(self):
        self.assertEqual(diff.diff_shapes(shape({"a": 1}), shape({"a": 2})), [])

    def test_added_removed_renamed(self):
        out = diff.diff_shapes(shape({"start": "2026-12-12T10:00:00Z"}),
                               shape({"start_time": "2026-12-12T10:00:00Z", "x": 1}))
        what = {c.path: (c.level, c.what) for c in out}
        self.assertEqual(what["$.start"], ("breaking", "removed (renamed to start_time?)"))
        self.assertEqual(what["$.x"][0], "additive")

    def test_type_changes(self):
        self.assertEqual(changes({"p": 0}, {"p": "0.00"}), {("$.p", "breaking")})
        self.assertEqual(changes({"p": 1}, {"p": None}), {("$.p", "breaking")})
        self.assertEqual(changes({"d": "2026-12-12"}, {"d": "Dec 12"}), {("$.d", "breaking")})

    def test_becoming_optional_is_breaking(self):
        out = changes([{"a": 1, "b": 2}], [{"a": 1, "b": 2}, {"a": 3}])
        self.assertIn(("$[].b", "breaking"), out)
        self.assertEqual(changes([{"a": 1}, {"a": 2, "b": 1}], [{"a": 1, "b": 2}]), {("$[].b", "additive")})

    def test_nested(self):
        out = changes({"data": {"nodes": [{"assignee": {"name": "a"}}]}},
                      {"data": {"nodes": [{"assignee": None}, {"assignee": {"name": "b"}}]}})
        self.assertEqual(out, {("$.data.nodes[].assignee", "breaking")})

    def test_verdict(self):
        self.assertEqual(diff.verdict([]), "same")
        self.assertEqual(diff.verdict([], cosmetic=True), "cosmetic")
        self.assertEqual(diff.verdict([diff.Change("$", "additive", ""), diff.Change("$", "breaking", "")]),
                         "breaking")

    def test_touches(self):
        self.assertTrue(diff.touches("$.slots", "$.slots[].start"))
        self.assertTrue(diff.touches("$.slots[].start", "$.slots"))
        self.assertTrue(diff.touches("$.a.b", "$.a.b"))
        self.assertFalse(diff.touches("$.slots[].start_time", "$.slots[].start"))
        self.assertFalse(diff.touches("$.deposit", "$.slots[].start"))


def node(role, ident=None, kids=(), **kw):
    n = {"role": role, **kw}
    if ident:
        n["identifier"] = ident
    if kids:
        n["children"] = list(kids)
    return n


class TreeDiffTests(unittest.TestCase):
    def base(self, rows=2, title="Send", extra=()):
        return node("Win", kids=[
            node("List", "inbox", [node("Row", title=f"msg {i}") for i in range(rows)]),
            node("Group", "pane", [node("TextArea", "body", editable=True),
                                   node("Button", "send", title=title, enabled=True), *extra])])

    def test_rows_and_text_are_not_structure(self):
        out, text = diff.diff_trees(self.base(2), self.base(7, title="Send now"))
        self.assertEqual(out, [])
        self.assertEqual(len(text), 1)

    def test_added_and_removed(self):
        out, _ = diff.diff_trees(self.base(), self.base(extra=[node("Button", "attach")]))
        self.assertEqual([(c.level, c.what) for c in out], [("additive", "added")])
        out, _ = diff.diff_trees(self.base(extra=[node("Button", "attach")]), self.base())
        self.assertEqual([(c.level, c.what) for c in out], [("breaking", "removed")])

    def test_moved_and_role_change(self):
        old = self.base()
        new = node("Win", kids=[node("List", "inbox", [node("Row")]), node("Group", "pane", [
            node("Group", "composer", [node("WebArea", "body", editable=True),
                                       node("Button", "send", enabled=False)])])])
        out, _ = diff.diff_trees(old, new)
        whats = sorted(c.what.split(" at ")[0].split(" to ")[0] for c in out)
        self.assertEqual(whats, ["added", "became WebArea", "enabled changed from True", "moved"])

    def test_removed_subtree_reported_once(self):
        old = node("Win", kids=[node("Group", "g", [node("Button", "a"), node("Button", "b")])])
        out, _ = diff.diff_trees(old, node("Win"))
        self.assertEqual([c.path for c in out], ["/Win/Group#g"])

    def test_selectors(self):
        found = diff.selectors_found(self.base(), ["**/Button#send", "/Win/Group#pane/*", "**/Nope"])
        self.assertEqual(len(found["**/Button#send"]), 1)
        self.assertEqual(len(found["/Win/Group#pane/*"]), 2)
        self.assertEqual(found["**/Nope"], [])
