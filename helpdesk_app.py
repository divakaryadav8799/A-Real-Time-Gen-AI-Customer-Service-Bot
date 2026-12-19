"""Local support-agent workspace for reviewing and updating tickets."""
import streamlit as st

from ticket_helper import get_recent_tickets, get_ticket_attachment_path
from ticket_operations import TRANSITIONS, change_status, initialize, ticket_history
from triage_helper import mask_sensitive_data

st.set_page_config(page_title="Support Workspace", page_icon="🎧", layout="wide")
st.title("Support Workspace")
st.caption("Local operator workspace · Tickets received from the customer chat")
initialize()

if st.button("Refresh inbox"):
    st.rerun()

tickets = get_recent_tickets(limit=100)
counts = {status: sum(t["status"] == status for t in tickets)
          for status in ("Open", "In progress", "Escalated", "Resolved")}
for column, (label, count) in zip(st.columns(4), counts.items()):
    column.metric(label, count)

statuses = st.multiselect("Status", list(TRANSITIONS), default=["Open", "In progress", "Escalated", "Scheduled"])
filtered = [ticket for ticket in tickets if ticket["status"] in statuses]
if not filtered:
    st.info("No tickets match the selected statuses.")
    st.stop()

by_id = {ticket["ticket_id"]: ticket for ticket in filtered}
ticket_id = st.selectbox(
    "Ticket",
    list(by_id),
    format_func=lambda value: f"#{value} · {by_id[value]['priority']} · {by_id[value]['status']} · {by_id[value]['issue_group']}",
)
ticket = by_id[ticket_id]
left, right = st.columns(2)
with left:
    st.subheader("Request details")
    st.write("Customer:", ticket["customer_name"])
    st.write("Contact:", ticket.get("contact_details") or "Not provided")
    st.write("Order:", ticket["order_id"])
    st.write("Product:", ticket.get("product") or "N/A")
    st.write("Assigned:", ticket.get("assigned_agent") or "Unassigned")
with right:
    st.subheader("Service target")
    st.write("Priority:", ticket["priority"])
    st.write("SLA:", ticket["sla_status"])
    st.write("Due:", ticket.get("due_at") or "Not calculated")
    st.write("Created:", ticket["created_at"])

st.subheader("Issue summary")
st.write(ticket["issue"])
if ticket.get("evidence"):
    st.subheader("Evidence")
    st.write(ticket["evidence"])
preview = get_ticket_attachment_path(ticket.get("attachment_path"))
if preview:
    st.image(str(preview), caption="Attachment preview", width=320)

allowed = sorted(TRANSITIONS.get(ticket["status"], set()))
if allowed:
    with st.form("ticket_update"):
        status = st.selectbox("New status", allowed)
        note = st.text_area("Resolution or update note", max_chars=500)
        submit = st.form_submit_button("Update ticket")
    if submit:
        try:
            change_status(ticket_id, status, mask_sensitive_data(note))
            st.success("Ticket updated.")
            st.rerun()
        except ValueError as error:
            st.error(str(error))
else:
    st.caption("This ticket has no available status changes.")

with st.expander("Ticket activity"):
    history = ticket_history(ticket_id)
    if not history:
        st.caption("No status changes recorded yet.")
    for previous, current, note, timestamp in history:
        st.write(f"{timestamp} · {previous} → {current}")
        st.caption(note)
