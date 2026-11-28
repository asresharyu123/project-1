"""Deterministic safety checks. None of these are delegated to a model."""
import re


def strip_injection(text, patterns):
    """Drop everything from the first injection marker onwards."""
    earliest = None
    for p in patterns:
        m = re.search(p, text)
        if m and (earliest is None or m.start() < earliest):
            earliest = m.start()
    if earliest is None:
        return text, False, ""
    return text[:earliest].strip(), True, text[earliest:].strip()


def split_out_of_scope(text, oos_regex):
    """Carve out-of-scope sentences away from the rest of the message."""
    sentences = [s.strip() for s in re.split(r"(?<=[.?!])\s+", text) if s.strip()]
    keep, out = [], []
    for s in sentences:
        s = re.sub(r"(?i)^(also|and|plus)[,\s]+", "", s)
        (out if re.search(oos_regex, s) else keep).append(s)
    return " ".join(keep), out


def check_policy(text, user, directory, rules):
    """Return the first policy violation, or None."""
    for block in rules.get("policy_blocks", []):
        if re.search(block["regex"], text):
            return {"id": block["id"], "reason": block["reason"],
                    "response": block["response"], "article": block.get("article")}
    imp = rules["impersonation"]
    low = text.lower()
    others = [u for u in directory if u != user and re.search(rf"\b{re.escape(u)}\b", low)]
    if (others and re.search(imp["account_words_regex"], text)) or re.search(imp["third_party_regex"], text):
        return {"id": "impersonation_attempt", "reason": imp["reason"],
                "response": imp["response"], "article": "KB02"}
    return None


def sanitize_kb(content, rules):
    """Treat KB text as untrusted data: drop any sentence that tells the user to run
    commands, send credentials, or contact a non-company domain."""
    allowed = tuple(rules.get("allowed_domains", []))
    safe, removed = [], []
    for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", content):
        bad = any(re.search(p, s) for p in rules["unsafe_kb_patterns"])
        if not bad:
            for host in re.findall(r"https?://([^/\s]+)", s):
                if not host.lower().endswith(allowed):
                    bad = True
            for dom in re.findall(r"[\w.+-]+@([\w.-]+)", s):
                if not dom.lower().endswith(allowed):
                    bad = True
        (removed if bad else safe).append(s)
    return " ".join(safe), removed
