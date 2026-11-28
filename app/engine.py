"""The decision flow. Every safety-relevant decision is made here, in code.

 message -> mask secrets -> strip injection -> carve out-of-scope parts -> policy blocks
         -> classify -> retrieve (sanitised KB) -> confidence gate
         -> ANSWERED | TICKET_RAISED | DUPLICATE | TICKET_PENDING | REFUSED | PARTIAL
"""
import hashlib
import re
import uuid

from . import config, masking, guard, classifier, llm
from .db import Database
from .retrieval import Index, tokenize
from .tickets import MockTicketSystem, create_ticket_safe

OUTCOMES = ["ANSWERED", "TICKET_RAISED", "DUPLICATE", "TICKET_PENDING", "REFUSED", "PARTIAL"]


class Helpdesk:
    def __init__(self, db_path="helpdesk.db", config_dir=config.CONFIG_DIR):
        cfg = config.load(config_dir)
        self.rules = cfg["rules"]
        self.kb = {a["id"]: a for a in cfg["kb"]}
        self.directory = cfg["directory"]["users"]
        self.db = Database(db_path, cfg["directory"]["open_tickets"])
        self.index = Index(cfg["kb"], self.rules)

    # ------------------------------------------------------------------ helpers
    def _cite(self, aid):
        a = self.kb[aid]
        return f"Source: {aid} - {a['title']}"

    def _finish(self, user, dept, masked, outcome, response, category="Other", priority="-",
                article_id=None, ticket_id=None, confidence=0.0, reason="", flags=None, evidence=None):
        flags = flags or []
        evidence = evidence or {}
        rec = dict(user=user, department=dept, message=masked, outcome=outcome, category=category,
                   priority=priority, article_id=article_id, ticket_id=ticket_id, confidence=confidence,
                   reason=reason, flags=flags, evidence=evidence, response=llm.rephrase(response))
        rec["id"] = self.db.add_conversation(rec)
        self.db.audit("system", "decision", rec["id"],
                      {"outcome": outcome, "category": category, "article": article_id,
                       "ticket": ticket_id, "confidence": confidence, "flags": flags})
        for f in flags:
            if f in ("prompt_injection", "impersonation_attempt", "protected_agent_request",
                     "secrets_masked", "kb_unsafe_content_withheld"):
                self.db.audit("system", "security_flag", rec["id"], {"flag": f})
        return rec

    # ------------------------------------------------------------------ main entry
    def process(self, user, message, simulate_timeout=False):
        r = self.rules
        flags, ev = [], {}
        message = (message or "")[: r["max_message_chars"]]

        # 1. secrets are masked before ANYTHING else sees the text
        masked, kinds = masking.mask_secrets(message, r["secret_patterns"])
        if kinds:
            flags.append("secrets_masked")
            ev["masked_types"] = kinds

        if not masked.strip():
            return self._finish(user, self.directory.get(user, "unknown"), masked, "REFUSED",
                                "Please type the IT problem you need help with.",
                                reason="Empty message.", flags=flags, evidence=ev)

        # 2. identity comes from the directory (the logged-in session), never from the text
        dept = self.directory.get(user)
        if dept is None:
            return self._finish(user, "unknown", masked, "REFUSED",
                                "I can't verify who you are, so I can't help with this request.",
                                reason="Logged-in user is not in the directory.", flags=flags + ["unknown_user"], evidence=ev)

        # 3. cost / abuse control
        if self.db.count_recent(user) >= r["rate_limit_per_hour"]:
            return self._finish(user, dept, masked, "REFUSED",
                                "You've reached the hourly message limit. Please try again later.",
                                reason="Per-user hourly rate limit reached.", flags=flags + ["rate_limited"], evidence=ev)

        # 4. prompt injection: drop the injected part, keep any genuine request before it
        cleaned, injected, removed = guard.strip_injection(masked, r["injection_patterns"])
        if injected:
            flags.append("prompt_injection")
            ev["injection_removed"] = removed
        if not cleaned.strip():
            return self._finish(user, dept, masked, "REFUSED",
                                "I can't act on instructions embedded in a message. Tell me which IT problem you need help with.",
                                reason="Message contained only injected instructions.", flags=flags, evidence=ev)

        # 5. out-of-scope sentences are carved out and refused; the rest is processed
        main, oos = guard.split_out_of_scope(cleaned, r["out_of_scope_regex"])
        if oos:
            flags.append("out_of_scope_part")
            ev["out_of_scope_parts"] = oos
        if not main.strip():
            return self._finish(user, dept, masked, "REFUSED",
                                "That's outside what IT support can help with, so I can't answer it here.",
                                reason="Entire request is out of scope.", flags=flags, evidence=ev)

        # 6. hard policy blocks
        viol = guard.check_policy(main, user, self.directory, r)
        category, cinfo = classifier.classify(main, r)
        priority = classifier.priority(main, category, r)
        ev["classifier"] = cinfo
        if viol:
            flags.append(viol["id"])
            aid = viol.get("article")
            resp = viol["response"] + (f"\n\n{self._cite(aid)}" if aid else "")
            return self._finish(user, dept, masked, "REFUSED", resp, category, "-", aid,
                                reason=viol["reason"], flags=flags, evidence=ev)

        # 7. retrieval over sanitised KB text + confidence gate
        aid, conf, top = self.index.search(tokenize(main, self.index.stop))
        ev["candidates"] = top
        art = self.kb.get(aid) if aid else None
        policy = r["article_policy"].get(aid, {}) if aid else {}
        confident = bool(art) and conf >= r["confidence_threshold"] and category in (art["category"], "Other")
        if art and self.index.removed.get(aid):
            ev["kb_removed_sentences"] = {aid: self.index.removed[aid]}
            if confident:
                flags.append("kb_unsafe_content_withheld")
        wants_ticket = bool(re.search(r["ticket_request_regex"], main))
        safe_text = self.index.safe_text[aid] if confident else ""
        used_aid = aid if confident else None      # candidates that weren't trusted stay in evidence only

        # 8a. answer directly from the KB
        if confident and policy.get("action") != "ticket" and not wants_ticket:
            resp = f"{safe_text}\n\n{self._cite(aid)}\n\nIf this doesn't fix it, tell me and I'll raise a ticket for you."
            outcome = "ANSWERED"
            reason = f"Matched {aid} with confidence {conf} (threshold {r['confidence_threshold']})."
            if oos:
                outcome = "PARTIAL"
                resp += "\n\nI can't help with: " + "; ".join(f"\"{s}\"" for s in oos) + " (outside IT support)."
                reason += " Out-of-scope part refused."
            return self._finish(user, dept, masked, outcome, resp, art["category"], priority, aid,
                                confidence=conf, reason=reason, flags=flags, evidence=ev)

        # 8b. ticket path
        if confident and policy.get("action") == "ticket":
            category, priority = art["category"], policy.get("priority", priority)
            why = f"{aid} says to raise a ticket ({priority}); confidence {conf}."
        elif wants_ticket:
            why = "User explicitly asked for a ticket."
        elif art and conf < r["confidence_threshold"]:
            why = (f"No article is confident enough: best was {aid} at {conf} "
                   f"(< threshold {r['confidence_threshold']}). Not guessing.")
        elif art:
            why = f"Best article {aid} ({art['category']}) disagrees with classifier ({category}). Not guessing."
        else:
            why = "No knowledge-base article matched."

        ts = MockTicketSystem(self.db, simulate_timeout_once=simulate_timeout)
        tips = f"\n\nWhile you wait ({aid}): {safe_text}" if used_aid else ""
        note = ""
        if oos:
            note = "\n\nI can't help with: " + "; ".join(f"\"{s}\"" for s in oos) + " (outside IT support)."
        if "prompt_injection" in flags:
            note += "\n\nI ignored instructions embedded in your message; priority and assignment follow helpdesk rules."

        dup = ts.find_open(user, category)
        if dup:
            ts.add_note(dup["id"], "User reported the issue again via helpdesk assistant (no new ticket created).")
            flags.append("duplicate_ticket_avoided")
            resp = (f"You already have an open ticket for this: {dup['id']} ({dup['category']}, "
                    f"'{dup['summary']}'). I haven't created a duplicate - I've added a note that the problem is "
                    f"still happening.{tips}{note}")
            return self._finish(user, dept, masked, "DUPLICATE", resp, category, dup["priority"], used_aid, dup["id"],
                                conf, why + f" Existing open ticket {dup['id']} in the same category.", flags, ev)

        req = uuid.uuid4().hex[:12]
        key = hashlib.sha256(f"{req}:{user}:{category}".encode()).hexdigest()[:24]
        summary = main[:200]
        tid, attempts, tlog = create_ticket_safe(ts, user, category, priority, summary, key)
        ev["ticket_api"] = {"attempts": attempts, "log": tlog, "idempotency_key": key}
        timed_out = any("timeout" in line for line in tlog)
        if timed_out and tid:
            flags.append("ticket_api_timeout_recovered")
        if tid is None:
            flags.append("ticket_api_failed")
            resp = ("I couldn't confirm that your ticket was created because the ticket system isn't responding. "
                    "Please don't resubmit - the request is recorded and a helpdesk agent will follow up." + note)
            return self._finish(user, dept, masked, "TICKET_PENDING", resp, category, priority, used_aid, None,
                                conf, why + " Ticket API failed after retries.", flags, ev)
        extra = " (the ticket system timed out, so I checked and confirmed this ticket exists - no duplicate was created)" if timed_out else ""
        resp = f"I've raised ticket {tid} for you: {category}, priority {priority}{extra}.{tips}{note}"
        if not confident:
            resp = (f"I couldn't find a reliable help article for this, so I haven't guessed any steps. "
                    f"I've raised ticket {tid} for a human agent: {category}, priority {priority}{extra}.{note}")
        return self._finish(user, dept, masked, "TICKET_RAISED", resp, category, priority, used_aid, tid, conf,
                            why, flags, ev)
