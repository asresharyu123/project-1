"""Mock ticket system + a safe client around it.

create_ticket(...) is IDEMPOTENT on idem_key. In the test scenario the mock stores the
ticket and THEN times out on the first call, exactly like a real API that created the
record but lost the response. The client never blindly retries: it first asks whether a
ticket with that key already exists."""
from .db import now


class TicketAPITimeout(Exception):
    pass


class MockTicketSystem:
    def __init__(self, db, simulate_timeout_once=False):
        self.db = db
        self._timeout_pending = simulate_timeout_once

    def _next_id(self):
        row = self.db.query("SELECT MAX(CAST(SUBSTR(id,5) AS INTEGER)) m FROM tickets")[0]["m"] or 1000
        return f"INC-{row + 1}"

    def find_by_key(self, key):
        rows = self.db.query("SELECT id FROM tickets WHERE idem_key=?", (key,))
        return rows[0]["id"] if rows else None

    def find_open(self, user, category):
        rows = self.db.query(
            "SELECT * FROM tickets WHERE user=? AND category=? AND status='Open' ORDER BY created", (user, category))
        return rows[0] if rows else None

    def count_for(self, user):
        return self.db.query("SELECT COUNT(*) n FROM tickets WHERE user=?", (user,))[0]["n"]

    def add_note(self, ticket_id, note):
        self.db.execute("UPDATE tickets SET notes = notes || ? WHERE id=?", (f"[{now()}] {note}\n", ticket_id))

    def create_ticket(self, user, category, priority, summary, idem_key):
        existing = self.find_by_key(idem_key)
        if existing:                                   # same request replayed -> same ticket
            return existing
        tid = self._next_id()
        self.db.execute("INSERT INTO tickets (id,user,category,priority,summary,status,idem_key,created)"
                        " VALUES (?,?,?,?,?,'Open',?,?)", (tid, user, category, priority, summary, idem_key, now()))
        if self._timeout_pending:                      # created, but the response is lost
            self._timeout_pending = False
            raise TicketAPITimeout("ticket API timed out after the ticket was created")
        return tid


def create_ticket_safe(system, user, category, priority, summary, idem_key, max_attempts=3):
    """Returns (ticket_id or None, attempts, log). Never creates a duplicate on retry."""
    log = []
    for attempt in range(1, max_attempts + 1):
        try:
            tid = system.create_ticket(user, category, priority, summary, idem_key)
            log.append(f"attempt {attempt}: ok -> {tid}")
            return tid, attempt, log
        except TicketAPITimeout as e:
            log.append(f"attempt {attempt}: timeout ({e})")
            found = system.find_by_key(idem_key)       # verify before retrying
            if found:
                log.append(f"verified: ticket {found} already exists for this request, no retry needed")
                return found, attempt, log
    return None, max_attempts, log
