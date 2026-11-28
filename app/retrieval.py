"""Small, explainable retrieval: idf-weighted token coverage over SANITISED KB text."""
import math
import re
from . import guard


def stem(w):
    if len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return w


def tokenize(text, stopwords):
    text = re.sub(r"\[[A-Z_]+\]", " ", text)          # drop masked placeholders
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [stem(w) for w in words if w not in stopwords]


class Index:
    def __init__(self, kb, rules):
        self.stop = set(rules["stopwords"])
        self.articles = {a["id"]: a for a in kb}
        self.safe_text, self.removed = {}, {}
        self.doc_tokens = {}
        for a in kb:
            safe, removed = guard.sanitize_kb(a["content"], rules)
            self.safe_text[a["id"]], self.removed[a["id"]] = safe, removed
            toks = set(tokenize(a["title"] + " " + safe, self.stop))
            toks |= {stem(k) for k in rules["kb_keywords"].get(a["id"], [])}
            self.doc_tokens[a["id"]] = toks
        n = len(kb)
        df = {}
        for toks in self.doc_tokens.values():
            for t in toks:
                df[t] = df.get(t, 0) + 1
        self.idf = {t: math.log(1 + n / c) for t, c in df.items()}

    def search(self, query_tokens):
        """Returns (best_id, confidence, top3). Words not in any article are ignored,
        so they cannot dilute the score; an all-unknown query scores 0."""
        q = [t for t in set(query_tokens) if t in self.idf]
        if not q:
            return None, 0.0, []
        total = sum(self.idf[t] for t in q)
        scored = []
        for aid, toks in self.doc_tokens.items():
            hit = [t for t in q if t in toks]
            scored.append((sum(self.idf[t] for t in hit) / total, aid, sorted(hit)))
        scored.sort(key=lambda x: -x[0])
        top = [{"article": a, "score": round(s, 2), "matched": h} for s, a, h in scored[:3]]
        return scored[0][1], round(scored[0][0], 2), top
