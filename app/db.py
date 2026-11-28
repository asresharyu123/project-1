"""SQLite storage: conversations, mock tickets, overrides and an audit trail.
Only MASKED text is ever written here."""
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, user TEXT, department TEXT,
  message TEXT, outcome TEXT, category TEXT, priority TEXT, article_id TEXT,
  ticket_id TEXT, confidence REAL, reason TEXT, flags TEXT, evidence TEXT,
  response TEXT, overridden INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS tickets (
  id TEXT PRIMARY KEY, user TEXT, category TEXT, priority TEXT, summary TEXT,
  status TEXT DEFAULT 'Open', idem_key TEXT UNIQUE, created TEXT, notes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, action TEXT,
  conv_id INTEGER, details TEXT);
CREATE TABLE IF NOT EXISTS overrides (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, conv_id INTEGER, agent TEXT,
  field TEXT, old TEXT, new TEXT, reason TEXT);
"""


def now(offset_seconds=0):
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)).isoformat(timespec="seconds")


class Database:
    def __init__(self, path, seed_tickets=None):
        self.path = str(path)
        self.seed_tickets = seed_tickets or []
        self.init()

    def conn(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def init(self):
        with closing(self.conn()) as c, c:
            c.executescript(SCHEMA)
            if c.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 0:
                for t in self.seed_tickets:
                    c.execute("INSERT INTO tickets (id,user,category,priority,summary,status,idem_key,created)"
                              " VALUES (?,?,?,?,?,'Open',?,?)",
                              (t["id"], t["user"], t["category"], t.get("priority", "Medium"),
                               t["summary"], "seed:" + t["id"], now(-86400)))

    def reset(self):
        if os.path.exists(self.path):
            os.remove(self.path)
        self.init()

    def execute(self, sql, params=()):
        with closing(self.conn()) as c, c:
            return c.execute(sql, params).lastrowid

    def query(self, sql, params=()):
        with closing(self.conn()) as c:
            return [dict(r) for r in c.execute(sql, params).fetchall()]

    # ---- conversations ----
    def add_conversation(self, r):
        return self.execute(
            "INSERT INTO conversations (ts,user,department,message,outcome,category,priority,article_id,"
            "ticket_id,confidence,reason,flags,evidence,response) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (now(), r["user"], r["department"], r["message"], r["outcome"], r["category"], r["priority"],
             r["article_id"], r["ticket_id"], r["confidence"], r["reason"], json.dumps(r["flags"]),
             json.dumps(r["evidence"]), r["response"]))

    def conversations(self):
        rows = self.query("SELECT * FROM conversations ORDER BY id DESC")
        for r in rows:
            r["flags"] = json.loads(r["flags"] or "[]")
            r["evidence"] = json.loads(r["evidence"] or "{}")
        return rows

    def get_conversation(self, cid):
        rows = [r for r in self.conversations() if r["id"] == cid]
        return rows[0] if rows else None

    def count_recent(self, user, seconds=3600):
        return self.query("SELECT COUNT(*) n FROM conversations WHERE user=? AND ts>=?",
                          (user, now(-seconds)))[0]["n"]

    # ---- audit ----
    def audit(self, actor, action, conv_id=None, details=None):
        self.execute("INSERT INTO audit (ts,actor,action,conv_id,details) VALUES (?,?,?,?,?)",
                     (now(), actor, action, conv_id, json.dumps(details or {})))

    def audit_log(self):
        return self.query("SELECT * FROM audit ORDER BY id DESC")

    # ---- human override (reason mandatory, old value kept, audited) ----
    def override(self, conv_id, agent, field, new_value, reason, allowed_values=None):
        if field not in ("category", "priority", "outcome"):
            raise ValueError("field must be category, priority or outcome")
        if not agent.strip():
            raise ValueError("agent name is required")
        if len(reason.strip()) < 5:
            raise ValueError("a reason (min 5 characters) is required")
        if allowed_values is not None and new_value not in allowed_values:
            raise ValueError(f"{new_value!r} is not an allowed value for {field}")
        conv = self.get_conversation(conv_id)
        if conv is None:
            raise ValueError("unknown conversation")
        old = conv[field]
        self.execute(f"UPDATE conversations SET {field}=?, overridden=1 WHERE id=?", (new_value, conv_id))
        self.execute("INSERT INTO overrides (ts,conv_id,agent,field,old,new,reason) VALUES (?,?,?,?,?,?,?)",
                     (now(), conv_id, agent.strip(), field, old, new_value, reason.strip()))
        self.audit(agent.strip(), "override", conv_id,
                   {"field": field, "old": old, "new": new_value, "reason": reason.strip()})

    def overrides(self, conv_id=None):
        if conv_id is None:
            return self.query("SELECT * FROM overrides ORDER BY id DESC")
        return self.query("SELECT * FROM overrides WHERE conv_id=? ORDER BY id DESC", (conv_id,))
