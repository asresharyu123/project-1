"""Rule-based category + priority. Categories and keywords come from rules.yaml."""
from .retrieval import tokenize, stem


def classify(text, rules):
    toks = set(tokenize(text, set(rules["stopwords"])))
    best, best_score, matched = "Other", 0, []
    for cat, kws in rules["category_keywords"].items():
        hit = [k for k in kws if stem(k) in toks]
        if len(hit) > best_score:          # strict > : ties go to the earlier category
            best, best_score, matched = cat, len(hit), hit
    return best, {"score": best_score, "matched": matched}


def priority(text, category, rules):
    p = rules["priority"]
    if category in p["high_categories"]:
        return "High"
    toks = set(tokenize(text, set(rules["stopwords"])))
    if any(stem(k) in toks for k in p["high_keywords"]):
        return "High"
    return "Medium"
