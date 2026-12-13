# drift-watch

Know when something you depend on changes shape, and whether the change
breaks you.

drift-watch fingerprints the **structure** of a JSON response or a UI
accessibility tree, not its contents. It keeps each distinct version and
labels every change:

- **cosmetic:** values or visible text changed; the structure is the same
- **additive:** something new appeared; old readers keep working
- **breaking:** a field or element was removed, renamed, retyped or moved,
  became optional or nullable, or was disabled

Each target lists what it actually relies on. A breaking change somewhere
else is reported as `changed`; only a change to what you rely on is
`broken`. Status changes go to a webhook, and `status` prints (or writes
an HTML page of) one line per target.

Standard library only. Python 3.9+.

## Two uses

**Agent actions on websites.** An agent that books a table reads
`slots[].start` and `slots[].hold_token`. If the site renames `start` to
`start_time`, the action fails for every customer until someone notices.
A canary check every few minutes catches it first, and says which action
broke and why.

**Apps that read other apps' screens.** A desktop assistant reads the
front window through accessibility APIs. When an app update moves the reply
box into a new group, or turns a text area into a web view, the assistant
quietly loses context. drift-watch diffs accessibility trees by role and
identifier, so new rows in a list or changed text don't count as drift but
a moved or disabled control does. Text from the screen passes through a
local scrubber (keys, tokens, emails, card numbers, phone numbers, secret
fields) before anything is stored.

## See it run

![Terminal: drift-watch check records a baseline, then alerts when the v2 files arrive](docs/images/cycle.png)

1. **Baseline:** the first check stores each target's structure as its baseline.
2. **Broken:** the booking response renamed `slots[].start`, which this target relies on.
3. **Changed, not broken:** a second reader of the same response relies on other fields, so it is only `changed`.
4. **UI requirement lost:** the mail app's reply box became a web view and the send button is disabled.
5. **Status page:** `status --html` writes the page shown below.

![Terminal: diff of two API responses with requirements, and diff of two accessibility trees](docs/images/diff.png)

1. **Affecting change:** `!` marks a breaking change to a path the reader requires.
2. **Reader verdict:** with `--requires`, diff says whether this reader is broken and exits 1.
3. **Moved control:** the send button moved into a new composer group.
4. **Disabled:** the same button's `enabled` flag went from True to False.
5. **Role change:** the reply text area became an `AXWebArea`.
6. **Cosmetic:** text changes are counted but are not drift.

![HTML status page with one row per target, its status and what changed](docs/images/status.png)

1. **Broken target:** red means a change hit something the target requires.
2. **What broke:** the required path that changed.
3. **Changed target:** amber means the structure changed but nothing it requires.
4. **UI detail:** which tree selectors no longer match a usable element.

The first and last images come from a config with the five file targets in `examples/demo.py`, checked once with the v1 files and once with the v2 files. The diffs are the commands shown; long tree paths are wrapped onto a second line.

## Try it

```bash
pip install .
python examples/demo.py
```

The demo checks five targets against v1 files, swaps in v2, and checks again:

```
target                 status     since      versions  detail
book-table             broken     1m ago            2  affected: $.slots[].start
book-table-v2-reader   changed    1m ago            2  6 change(s), breaking
mail-reply             broken     1m ago            2  not usable: **/AXTextArea#reply-body, **/AXButton#send (disabled or hidden)
mail-search            changed    1m ago            2  5 change(s), breaking
linear-issues          changed    1m ago            2  4 change(s), breaking
```

Both `book-table` targets read the same response. Only the one that reads
`slots[].start` is broken.

Compare two files directly:

```
$ drift-watch diff examples/agentweb/availability_v1.json examples/agentweb/availability_v2.json \
    --requires '$.slots[].start' --requires '$.slots[].hold_token'
verdict: breaking
   breaking  $.deposit  type changed from null to object
   additive  $.loyalty  added
   additive  $.slots[].currency  added
   breaking  $.slots[].price_per_person  type changed from integer to string
 ! breaking  $.slots[].start  removed (renamed to start_time?)
   additive  $.slots[].start_time  added
broken for this reader
```

```
$ drift-watch diff --tree examples/opsis/mail_v1.json examples/opsis/mail_v2.json
verdict: breaking
   breaking  /AXWindow/AXSplitGroup[]/AXGroup#reading-pane/AXButton#send  moved to .../AXGroup#composer/AXButton#send
   breaking  .../AXGroup#composer/AXButton#send  enabled changed from True to False
   breaking  .../AXTextArea#reply-body  became AXWebArea at .../AXGroup#composer/AXWebArea#reply-body
   additive  .../AXGroup#reading-pane/AXGroup#composer  added
   additive  /AXWindow/AXToolbar[]/AXButton#ai-summary  added
   cosmetic  text changed on 3 node(s)
```

(paths shortened here). The exit code is 1 when a change breaks what
`--requires` names, so `diff` works as a CI step too.

## Watching

A config lists targets. Each one reads a URL, a file or a command's
output, on its own schedule:

```json
{
  "store": "drift.db",
  "webhook": "env:DRIFT_WEBHOOK",
  "targets": [
    {"id": "book-table", "every": "5m",
     "url": "https://api.example.com/v1/restaurants/casa-lumbre/availability?party=4",
     "headers": {"Authorization": "env:EXAMPLE_API_TOKEN"},
     "requires": ["$.slots[].start", "$.slots[].hold_token"]},
    {"id": "mail-reply", "kind": "tree", "command": ["python3", "dump_tree.py", "Mail"],
     "requires": ["**/AXTextArea#reply-body", "**/AXButton#send"]}
  ]
}
```

```bash
drift-watch check examples/watch.json        # every target once; exit 1 if any is broken or failing
drift-watch watch examples/watch.json        # keep going, each target on its own interval
drift-watch status examples/watch.json --html status.html
drift-watch accept examples/watch.json book-table   # the new structure is fine: make it the baseline
```

- `env:NAME` reads secrets from the environment, so they stay out of the config.
- JSON requirements are paths like `$.data.issues.nodes[].assignee.name`. A
  change to a parent or a child of the path counts.
- Tree requirements are selectors over role paths. `**` matches any depth,
  `*` one level, and `Role#id` an element with that identifier.
- The baseline moves only on `accept`, or by itself for changes listed in a
  target's `auto_accept` (default: additive only).
- Alerts fire when a status changes, not on every check.
- A tree is JSON with `role`, an id (`identifier`, `AXIdentifier`,
  `automationId`, `id`), text fields and `children`. Siblings without an id
  are merged (`AXRow[]`), so list length is not structure.

Other commands: `shape FILE [--paths]` prints a structure and its
fingerprint; `scrub FILE` prints a file with secrets removed.

## Limits

- Shapes come from the responses seen. A field that is null in every sample
  looks like a null field, until it isn't.
- Elements without identifiers are matched by role only, so two unlabeled
  buttons in one group can't be told apart.
- The scrubber is pattern-based. It catches common keys and personal
  details, not everything.
- There is no tree exporter here; `command` targets run your own (for
  example one built on macOS AXUIElement or Windows UI Automation).

## License

MIT
