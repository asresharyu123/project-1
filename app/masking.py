"""Secret masking. Runs FIRST, in code. Everything after this point (classifier,
retrieval, ticket summary, logs, DB, any LLM call) only ever sees the masked text."""
import re


def mask_secrets(text, patterns):
    found = []
    for p in patterns:
        rx = re.compile(p["regex"])

        def repl(m, name=p["name"], rx=rx):
            found.append(name)
            if "secret" in rx.groupindex:
                start = m.start()
                s, e = m.span("secret")
                whole = m.group(0)
                return whole[: s - start] + f"[{name}]" + whole[e - start:]
            return f"[{name}]"

        text = rx.sub(repl, text)
    return text, sorted(set(found))
