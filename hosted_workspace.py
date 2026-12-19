from datetime import datetime
import streamlit as st
from routing_helper import assign_agent
from sla_helper import business_now, get_sla_status
from ticket_operations import TRANSITIONS

def render_workspace(persist):
    with st.expander("Support workspace"):
        st.caption("Tickets from this demo session only.")
        tickets = st.session_state.tickets
        if not tickets:
            st.info("No support requests yet.")
            return
        for column, status in zip(st.columns(4), ["Open", "In progress", "Escalated", "Resolved"]):
            column.metric(status, sum(t["status"] == status for t in tickets))
        by_id = {t["id"]: t for t in tickets}
        selected = st.selectbox("Ticket", list(reversed(by_id)), key="workspace_ticket")
        ticket = by_id[selected]
        st.write(f"Ticket #{selected} · {ticket['priority']} · {ticket['status']}")
        st.write(ticket["issue"])
        if ticket.get("preview"):
            st.image(ticket["preview"], caption="Attachment preview")
        if ticket.get("ocr"):
            st.text(ticket["ocr"])
        created = datetime.fromisoformat(ticket["created_at"]) if ticket.get("created_at") else business_now()
        st.caption(f"Agent: {ticket.get('agent', 'Unassigned queue')} · SLA: {get_sla_status(ticket['priority'], created)} · Due: {ticket['due']}")
        options = sorted(TRANSITIONS.get(ticket["status"], set()))
        if options:
            with st.form("workspace_update"):
                status = st.selectbox("New status", options)
                note = st.text_area("Activity note")
                update = st.form_submit_button("Update ticket")
            if update:
                if not note.strip():
                    st.error("Enter an activity note.")
                else:
                    ticket.setdefault("activity", []).append({"from": ticket["status"], "to": status, "note": note.strip(), "at": business_now().isoformat()})
                    ticket["status"] = status
                    persist()
                    st.rerun()
        for event in ticket.get("activity", []):
            st.caption(f"{event['at']} · {event['from']} → {event['to']}")
            st.write(event["note"])

def ticket_assignment(issue, priority, tickets):
    workloads = {}
    for ticket in tickets:
        if ticket["status"] in {"Open", "In progress", "Escalated", "Scheduled"}:
            agent = ticket.get("agent", "")
            workloads[agent] = workloads.get(agent, 0) + 1
    return assign_agent(issue, priority, workloads, business_now())
