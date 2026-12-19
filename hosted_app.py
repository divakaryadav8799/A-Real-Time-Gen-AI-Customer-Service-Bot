"""Customer-facing support demonstration on Streamlit Cloud."""
from datetime import datetime, timedelta
import streamlit as st
from attachment_helper import AttachmentError, analyze_attachment_data
from langchain_helper import contextualize_question, generate_answer, search_policies
from priority_helper import calculate_priority
from sla_helper import calculate_due_time, business_now
from triage_helper import analyze_message, mask_sensitive_data

st.set_page_config(page_title="Customer Support Assistant", page_icon="💬")
st.title("Customer Support Assistant")
st.caption("Training demonstration · Use fictional information only.")
SUPPORT_PHONE = "1245120000"
QUESTIONS = ["How do I return my order?", "How can I track my order?", "Where is my parcel?", "How can I contact the support team?", "What is the exchange policy for my order?", "How long does a refund take?", "Can I cancel my order?", "I was charged twice", "How do I reset my password?", "What is my warranty period?"]
defaults = {"messages": [], "tickets": [], "handoff_issue": "", "form_open": False, "unresolved": 0, "negative_since": None, "feedback": {}, "handoff_version": 0}
for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value
with st.sidebar:
    st.subheader("Project overview")
    if st.button("Clear chat"):
        for key in defaults:
            if key != "tickets":
                st.session_state[key] = defaults[key].copy() if isinstance(defaults[key], (list, dict)) else defaults[key]
        st.rerun()
    with st.expander("Recent demo tickets"):
        if not st.session_state.tickets:
            st.caption("No tickets in this session.")
        for ticket in reversed(st.session_state.tickets):
            st.write(f"#{ticket['id']} · {ticket['priority']} · {ticket['status']}")
            st.caption(f"Order: {ticket['order']} · Due: {ticket['due']}")
            st.write(ticket["issue"])
            if ticket.get("preview"):
                st.image(ticket["preview"], caption="Attachment preview")
            if ticket.get("ocr"):
                st.text(ticket["ocr"])
    if st.button("Clear demo tickets"):
        st.session_state.tickets = []
        st.rerun()
for index, message in enumerate(st.session_state.messages):
    with st.chat_message(message["role"]):
        st.write(message["content"])
        for source in message.get("sources", []):
            with st.expander(f"Policy {source.get('policy_id', '')}"):
                st.write(source.get("policy_text", ""))
        if message["role"] == "assistant":
            if message.get("contact_number"):
                st.link_button(f"📞 Call support: {message['contact_number']}", f"tel:{message['contact_number']}")
            if message.get("offer_handoff"):
                if st.button("Request human support", key=f"handoff_{index}"):
                    st.session_state.handoff_issue = message.get("issue", "")
                    st.session_state.handoff_version += 1
                    st.session_state.form_open = True
                    st.rerun()
            left, right = st.columns(2)
            for column, label in ((left, "Helpful"), (right, "Not helpful")):
                with column:
                    if st.button(label, key=f"feedback_{index}_{label}"):
                        st.session_state.feedback[index] = label
                        st.rerun()
            if index in st.session_state.feedback:
                st.caption("Thanks for your feedback.")
st.subheader("Common questions")
st.caption("Select a question to send it directly to the chat.")
columns = st.columns(2)
selected = None
for index, item in enumerate(QUESTIONS):
    with columns[index % 2]:
        if st.button(item, key=f"question_{index}", use_container_width=True):
            selected = item
typed = st.chat_input("Ask about returns, delivery, payments, or your account")
question = typed or selected
if question:
    previous = [m["content"] for m in st.session_state.messages if m["role"] == "user"][-10:]
    triage = analyze_message(question, st.session_state.messages)
    st.session_state.unresolved += 1
    sentiment = triage.get("sentiment", "neutral")
    if sentiment in {"negative", "frustrated", "sarcastic"} and not st.session_state.negative_since:
        st.session_state.negative_since = datetime.now()
    timed_out = bool(st.session_state.negative_since and datetime.now() - st.session_state.negative_since >= timedelta(minutes=15))
    handoff = triage.get("needs_human", False) or st.session_state.unresolved >= 5 or timed_out
    sources = []
    if handoff:
        reason = triage.get("reason") or ("Repeated unresolved messages" if st.session_state.unresolved >= 5 else "Complaint unresolved for 15 minutes")
        reply = f"A human support agent should review this issue. Reason: {reason}. Call {SUPPORT_PHONE}, or select Request human support to prepare a ticket."
    else:
        try:
            with st.spinner("Finding relevant policies…"):
                sources = search_policies(contextualize_question(question, previous))
                reply = generate_answer(question, sources, response_language=triage.get("language", "English"))
        except Exception:
            reply = "The policy service could not complete this request. Please try again."
    st.session_state.messages.extend([{"role": "user", "content": question}, {"role": "assistant", "content": reply, "sources": sources, "contact_number": SUPPORT_PHONE if handoff else None, "offer_handoff": handoff, "issue": question if handoff else ""}])
    st.rerun()
if st.session_state.messages:
    st.caption(f"Unresolved chat messages: {st.session_state.unresolved}")
    left, right = st.columns(2)
    with left:
        if st.button("My issue is resolved", use_container_width=True):
            st.session_state.unresolved = 0
            st.session_state.negative_since = None
            st.session_state.handoff_issue = ""
            st.session_state.form_open = False
            for message in st.session_state.messages:
                message["offer_handoff"] = False
            st.rerun()
    with right:
        if st.button("My issue is not resolved yet", use_container_width=True):
            issue = next((m["content"] for m in reversed(st.session_state.messages) if m["role"] == "user"), "")
            st.session_state.messages.append({"role": "assistant", "content": f"Call support at {SUPPORT_PHONE}, or request human support.", "contact_number": SUPPORT_PHONE, "offer_handoff": True, "issue": issue})
            st.rerun()
if st.session_state.form_open:
    st.subheader("Request human support")
    st.caption("Use fictional details. Attachments and tickets stay in this session.")
    with st.form("handoff"):
        name = st.text_input("Customer name *")
        contact = st.text_input("Contact phone or email *")
        order = st.text_input("Order ID (or N/A) *")
        product = st.text_input("Product (or N/A) *")
        issue = st.text_area("Issue summary *", st.session_state.handoff_issue)
        evidence = st.text_area("Evidence or extra details (optional)")
        upload = st.file_uploader("Attach screenshot, image or PDF (optional, max 10 MB)", type=["png", "jpg", "jpeg", "webp", "pdf"])
        severity = st.selectbox("Severity", ["moderate", "high", "critical", "low"])
        urgency = st.selectbox("Urgency", ["normal", "high", "low"])
        impact = st.selectbox("Customer impact", ["single", "multiple", "widespread"])
        waiting = st.number_input("Minutes waiting", min_value=0, max_value=10080)
        submit = st.form_submit_button("Send support request")
    if submit:
        if not all(v.strip() for v in (name, contact, order, product, issue)):
            st.error("Complete all required fields.")
        else:
            analysis = None
            if upload:
                try:
                    with st.spinner("Reading attachment…"):
                        analysis = analyze_attachment_data(upload.name, upload.getvalue(), f"{issue} {order} {product} {evidence}")
                        if analysis["status"] != "ok":
                            st.error(analysis.get("message") or "Please upload a clearer file.")
                            st.stop()
                except AttachmentError as error:
                    st.error(str(error))
                    st.stop()
            sentiment = analyze_message(issue).get("sentiment", "neutral")
            priority, points, _ = calculate_priority(severity, urgency, impact, waiting, sentiment)
            due = calculate_due_time(priority, business_now())
            ticket_id = len(st.session_state.tickets) + 1
            st.session_state.tickets.append({"id": ticket_id, "name": name, "contact": contact, "order": order, "product": product, "issue": mask_sensitive_data(issue), "evidence": mask_sensitive_data(evidence), "priority": priority, "score": points, "due": str(due), "status": "Open", "preview": analysis.get("preview_bytes") if analysis else None, "ocr": analysis.get("masked_text", "") if analysis else ""})
            st.session_state.form_open = False
            st.session_state.handoff_issue = ""
            st.session_state.messages.append({"role": "assistant", "content": f"Demo ticket #{ticket_id} created. Priority: {priority}."})
            st.rerun()
