"""SQLite store: one row per distinct structure, a baseline per target, and every check."""

import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS versions (
  target TEXT, fp TEXT, kind TEXT, structure TEXT, sample TEXT,
  first_seen REAL, last_seen REAL, seen INTEGER DEFAULT 1,
  PRIMARY KEY (target, fp));
CREATE TABLE IF NOT EXISTS baselines (
  target TEXT PRIMARY KEY, fp TEXT, accepted_at REAL, how TEXT);
CREATE TABLE IF NOT EXISTS checks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, target TEXT, at REAL, status TEXT,
  verdict TEXT, fp TEXT, value_hash TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS checks_target ON checks (target, id);
"""


class Store:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def save_version(self, target, fp, kind, structure, sample, now=None):
        now = now or time.time()
        cur = self.db.execute("UPDATE versions SET last_seen=?, seen=seen+1 WHERE target=? AND fp=?",
                              (now, target, fp))
        if cur.rowcount == 0:
            self.db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?,?,1)",
                            (target, fp, kind, json.dumps(structure), json.dumps(sample), now, now))
        self.db.commit()

    def version(self, target, fp):
        row = self.db.execute("SELECT structure, sample, first_seen FROM versions WHERE target=? AND fp=?",
                              (target, fp)).fetchone()
        if not row:
            return None
        return {"structure": json.loads(row[0]), "sample": json.loads(row[1]), "first_seen": row[2]}

    def versions(self, target):
        return self.db.execute("SELECT fp, first_seen, last_seen, seen FROM versions WHERE target=? "
                               "ORDER BY first_seen", (target,)).fetchall()

    def baseline(self, target):
        row = self.db.execute("SELECT fp FROM baselines WHERE target=?", (target,)).fetchone()
        return row[0] if row else None

    def set_baseline(self, target, fp, how, now=None):
        self.db.execute("INSERT OR REPLACE INTO baselines VALUES (?,?,?,?)",
                        (target, fp, now or time.time(), how))
        self.db.commit()

    def record(self, target, status, verdict, fp, value_hash, detail, now=None):
        self.db.execute("INSERT INTO checks (target, at, status, verdict, fp, value_hash, detail) "
                        "VALUES (?,?,?,?,?,?,?)",
                        (target, now or time.time(), status, verdict, fp, value_hash, json.dumps(detail)))
        self.db.commit()

    def last_check(self, target):
        row = self.db.execute("SELECT at, status, verdict, fp, value_hash, detail FROM checks "
                              "WHERE target=? ORDER BY id DESC LIMIT 1", (target,)).fetchone()
        if not row:
            return None
        return dict(zip(("at", "status", "verdict", "fp", "value_hash"), row[:5]),
                    detail=json.loads(row[5]))

    def status_since(self, target):
        """When the current status began."""
        rows = self.db.execute("SELECT at, status FROM checks WHERE target=? ORDER BY id DESC",
                               (target,)).fetchall()
        if not rows:
            return None
        since = rows[0][0]
        for at, status in rows:
            if status != rows[0][1]:
                break
            since = at
        return since

    def targets(self):
        return [r[0] for r in self.db.execute(
            "SELECT DISTINCT target FROM checks UNION SELECT target FROM baselines ORDER BY 1")]
