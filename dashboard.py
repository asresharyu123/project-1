"""IT Helpdesk AI - chat + helpdesk-lead dashboard.   Run:  streamlit run dashboard.py"""
import json

import pandas as pd
import streamlit as st

from app.engine import Helpdesk, OUTCOMES
from evaluate import SCENARIOS, run_all

st.set_page_config(page_title="IT Helpdesk AI", page_icon=":telephone_receiver:", layout="wide")


@st.cache_resource
def get_hd():
    return Helpdesk("helpdesk.db")


hd = get_hd()
BADGE = {"ANSWERED": "🟢", "TICKET_RAISED": "🎫", "DUPLICATE": "🔁", "TICKET_PENDING": "⏳",
         "REFUSED": "🔴", "PARTIAL": "🟡"}

st.sidebar.title("IT Helpdesk AI")
page = st.sidebar.radio("Page", ["Chat", "Dashboard", "Review & override", "Audit log"])
st.sidebar.caption("Identity is taken from the logged-in session (simulated here), never from message text.")
if st.sidebar.button("Run all 11 test scenarios"):
    run_all(hd)
    st.sidebar.success("Scenarios added to the dashboard.")
if st.sidebar.button("Reset demo data"):
    hd.db.reset()
    st.sidebar.warning("Database reset.")


def detail(c):
    st.markdown(f"**Why:** {c['reason']}")
    st.markdown(f"**Flags:** {', '.join(c['flags']) or '-'}")
    st.text_area("Message as stored (masked)", c["message"], disabled=True, key=f"m{c['id']}{page}")
    st.text_area("Assistant response", c["response"], disabled=True, height=170, key=f"r{c['id']}{page}")
    with st.expander("Evidence (classifier, retrieval candidates, removed content, ticket API log)"):
        st.json(c["evidence"])


if page == "Chat":
    st.header("Chat")
    c1, c2 = st.columns([1, 3])
    user = c1.selectbox("Logged-in user (simulated SSO)", list(hd.directory))
    c1.caption(f"Department: {hd.directory[user]}")
    sim = c1.checkbox("Simulate ticket API timeout (first call)")
    msg = c2.text_area("Describe your IT issue", height=120)
    if c2.button("Send", type="primary") and msg.strip():
        rec = hd.process(user, msg, simulate_timeout=sim)
        c2.markdown(f"### {BADGE[rec['outcome']]} {rec['outcome']}")
        c2.info(rec["response"])
        with c2.expander("Details"):
            detail(rec)

elif page == "Dashboard":
    st.header("Dashboard")
    rows = hd.db.conversations()
    if not rows:
        st.info("No conversations yet. Use Chat, or click 'Run all 11 test scenarios' in the sidebar.")
    else:
        cols = st.columns(len(OUTCOMES) + 1)
        cols[0].metric("Total", len(rows))
        for col, o in zip(cols[1:], OUTCOMES):
            col.metric(f"{BADGE[o]} {o}", sum(1 for r in rows if r["outcome"] == o))
        f1, f2 = st.columns(2)
        fo = f1.multiselect("Filter outcome", OUTCOMES)
        fc = f2.multiselect("Filter category", sorted({r["category"] for r in rows}))
        view = [r for r in rows if (not fo or r["outcome"] in fo) and (not fc or r["category"] in fc)]
        df = pd.DataFrame([{
            "ID": r["id"], "Time (UTC)": r["ts"], "User": r["user"], "Dept": r["department"],
            "Outcome": f"{BADGE[r['outcome']]} {r['outcome']}", "Category": r["category"], "Priority": r["priority"],
            "Article": r["article_id"] or "-", "Ticket": r["ticket_id"] or "-", "Confidence": r["confidence"],
            "Flags": ", ".join(r["flags"]) or "-", "Overridden": "yes" if r["overridden"] else "",
            "Message (masked)": r["message"][:90]} for r in view])
        st.dataframe(df, width="stretch", hide_index=True)
        st.subheader("Conversation detail")
        if view:
            cid = st.selectbox("Conversation ID", [r["id"] for r in view])
            c = hd.db.get_conversation(cid)
            detail(c)
            ov = hd.db.overrides(cid)
            if ov:
                st.markdown("**Human overrides**")
                st.dataframe(pd.DataFrame(ov), hide_index=True, width="stretch")

elif page == "Review & override":
    st.header("Review & override")
    st.caption("A human agent can change category, priority or outcome. A reason is mandatory; the old value is kept and the change is audited.")
    rows = hd.db.conversations()
    if not rows:
        st.info("No conversations yet.")
    else:
        cid = st.selectbox("Conversation ID", [r["id"] for r in rows])
        c = hd.db.get_conversation(cid)
        st.write(f"**{c['user']}** ({c['department']}) - {BADGE[c['outcome']]} {c['outcome']} | {c['category']} | {c['priority']}")
        detail(c)
        with st.form("override"):
            agent = st.text_input("Your name (agent)")
            field = st.selectbox("Field", ["category", "priority", "outcome"])
            opts = {"category": hd.rules["categories"], "priority": ["High", "Medium", "Low"], "outcome": OUTCOMES}
            new = st.selectbox("New value", sorted({v for o in opts.values() for v in o}))
            reason = st.text_input("Reason (required)")
            if st.form_submit_button("Apply override"):
                try:
                    hd.db.override(cid, agent, field, new, reason, opts[field])
                    st.success("Override saved and audited.")
                except ValueError as e:
                    st.error(str(e))

else:
    st.header("Audit log")
    log = hd.db.audit_log()
    if log:
        df = pd.DataFrame(log)
        df["details"] = df["details"].apply(lambda s: json.dumps(json.loads(s))[:200])
        st.dataframe(df, width="stretch", hide_index=True)
    else:
        st.info("Nothing logged yet.")
