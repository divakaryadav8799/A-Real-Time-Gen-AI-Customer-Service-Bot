"""Shared workflow summary for the hosted demonstration."""
import streamlit as st
from streamlit_autorefresh import st_autorefresh
from hosted_store import inbox_tickets, update_inbox_ticket
from ticket_operations import TRANSITIONS

st.set_page_config(page_title="Support Workspace", page_icon="📋")
st.title("Support Workspace")
st.caption("Shared request queue · Workflow summaries only")
st_autorefresh(interval=15000, key="inbox_refresh")
if st.button("Refresh inbox"):
    st.rerun()

tickets = inbox_tickets()
for column, status in zip(st.columns(4), ("Open", "In progress", "Escalated", "Resolved")):
    column.metric(status, sum(t.get("status") == status for t in tickets))
if not tickets:
    st.info("No support requests yet.")
    st.stop()

by_id = {ticket["id"]: ticket for ticket in tickets}
selected = st.selectbox("Ticket", list(by_id), format_func=lambda i: f"#{i} · {by_id[i]['priority']} · {by_id[i]['status']}")
ticket = by_id[selected]
st.write("Assigned:", ticket.get("agent") or "Unassigned")
st.write("Due:", ticket.get("due") or "Not calculated")
options = sorted(TRANSITIONS.get(ticket["status"], set()))
if options:
    with st.form("update_ticket"):
        status = st.selectbox("New status", options)
        submit = st.form_submit_button("Update ticket")
    if submit:
        ticket["status"] = status
        update_inbox_ticket(ticket)
        st.rerun()
"""Separate workspace for reviewing a demo session's support requests."""
from uuid import UUID
import streamlit as st
from hosted_store import load_session, save_session
from hosted_workspace import render_workspace
from session_helper import load_chat_config
st.set_page_config(page_title="Support Workspace", page_icon="📋")
st.title("Support Workspace")
st.caption("Review support requests for a demo session.")
session_id = st.query_params.get("session") or st.text_input("Demo session ID")
if not session_id:
    st.info("Enter a demo session ID to view its tickets.")
    st.stop()
try:
    session_id = str(UUID(session_id))
except (ValueError, TypeError):
    st.error("Enter a valid demo session ID.")
    st.stop()
saved = load_session(session_id, load_chat_config()["resume_hours"])
if not saved:
    st.info("This session was not found or has expired.")
    st.stop()
updated, content = saved
st.session_state.tickets = content.get("tickets", [])
def persist():
    latest = load_session(session_id, load_chat_config()["resume_hours"])
    if latest:
        last_activity, current = latest
        current["tickets"] = st.session_state.tickets
        save_session(session_id, current, last_activity)
render_workspace(persist)
