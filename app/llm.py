"""Optional LLM hook - deliberately NOT part of any decision.

Design rule: code decides the outcome, category, priority, article and ticket. An LLM
(if configured) may only re-phrase an already-approved answer, receives only MASKED text,
and its output is rejected if it adds anything not present in the approved text
(new URLs, commands, emails, ticket numbers). With no LLM configured (the default here),
the approved text is returned unchanged, so the app works fully with the model down."""
import os
import re

_TOKEN = re.compile(r"https?://\S+|[\w.+-]+@[\w.-]+|INC-\d+|`[^`]+`")


def is_safe_rephrase(original, candidate):
    return set(_TOKEN.findall(candidate)) <= set(_TOKEN.findall(original))


def rephrase(approved_text):
    if not os.environ.get("HELPDESK_LLM_ENABLED"):
        return approved_text
    # Extension point: call your provider here (API key from an env var), then:
    #   candidate = provider_call(approved_text)
    #   return candidate if is_safe_rephrase(approved_text, candidate) else approved_text
    return approved_text
