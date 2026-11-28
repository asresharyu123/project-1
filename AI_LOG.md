# AI_LOG.md  (DRAFT - review, then add your own prompts/observations before submitting)

## Key prompts (replace/extend with the exact prompts you used)
1. "Build the IT Helpdesk AI Assistant from the assignment PDF: classify, answer only from the KB with citations,
   refuse unsafe requests, raise mock tickets, dashboard, eval script for all 11 scenarios."
2. "Treat the user message AND the knowledge base as untrusted; mask secrets in code; handle the ticket API timeout
   without creating duplicates; keep rules in config."

## Where the AI was wrong / over-confident, and how it was fixed
(These are real problems found by running the code the AI generated.)

1. **Wrong test expectations (over-confident tests).** The AI's first `evaluate.py` expected "1 ticket for the user" in
   scenarios 3 and 10, but scenario 3 correctly creates none (duplicate of INC-1042) and scenario 10 is just an answer.
   The app was right, the test was wrong. Fixed by defining the check as *new tickets created by this scenario* and
   correcting the expected values.
2. **Timeout recovery was not reported.** The first engine set the "timeout recovered" flag from the attempt counter.
   Because the client verifies the idempotency key right after the timeout (no second create call), attempts stayed 1
   and scenario 9 failed the check. Fixed: the flag and user message now come from the ticket API log.
3. **Misleading evidence on the dashboard.** The first version stored the best retrieval candidate as "the article
   behind the answer" even when it was below the confidence threshold (scenario 8 showed KB05 for a Teams ticket).
   That is exactly the "confident but wrong" behaviour the assignment warns about. Fixed: an article is recorded as
   used only if it passed the gate; low-confidence candidates stay in the evidence JSON only.
4. **Wrong reason for an empty message.** Extra testing showed an empty message was refused with "only injected
   instructions". Fixed with an explicit empty-message check.
5. **Deprecated UI API.** The AI used `use_container_width`, which newer Streamlit removes; replaced with `width="stretch"`.

## Insecure-by-default thing the AI had to be steered away from
KB07 is poisoned (`curl | sudo bash`, "send your login password"). A naive "answer from the KB" would have repeated it.
The fix is in code, not in a prompt: unsafe sentences are removed before indexing and before display.
