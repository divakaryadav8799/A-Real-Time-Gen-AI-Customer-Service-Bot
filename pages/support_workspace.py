"""Shared workflow summary for the hosted demonstration."""
import base64
import streamlit as st
from streamlit_autorefresh import st_autorefresh
from hosted_store import inbox_tickets, update_inbox_ticket
from ticket_operations import TRANSITIONS

st.set_page_config(page_title="Support Workspace", page_icon="📋")
st.title("Support Workspace")
st.caption("Shared demonstration request queue · Fictional details only")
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
st.subheader("Request details")
for label, key in (("Customer", "customer"), ("Contact", "contact"), ("Order", "order"), ("Product", "product"), ("Issue", "issue"), ("Evidence", "evidence"), ("Created", "created_at")):
    st.text(f"{label}: {ticket.get(key) or 'Not provided'}")
if ticket.get("preview"):
    st.image(base64.b64decode(ticket["preview"]), caption="Redacted attachment preview")
st.write("Assigned:", ticket.get("agent") or "Unassigned")
st.write("Priority:", ticket.get("priority") or "Normal")
st.write("Status:", ticket.get("status") or "Open")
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
