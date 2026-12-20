import streamlit as st
if st.query_params.get("view") == "workspace":
    import runpy
    from pathlib import Path
    runpy.run_path(str(Path(__file__).parent / "pages" / "support_workspace.py"), run_name="__main__")
    st.stop()

import streamlit as st
from datetime import datetime, timedelta
import base64
from uuid import UUID, uuid4
from streamlit_autorefresh import st_autorefresh
from hosted_language import LANGUAGES, localized_policy, handoff_text
from hosted_store import load_session, save_session, delete_session, queue_ticket, refresh_ticket_details
from hosted_workspace import ticket_assignment
from session_helper import load_chat_config, session_phase, build_conversation_summary
from triage_helper import analyze_message, mask_sensitive_data, is_resolved_text
from attachment_helper import AttachmentError, analyze_attachment_data
from langchain_helper import contextualize_question, generate_answer, search_policies
from priority_helper import calculate_priority
from sla_helper import calculate_due_time, business_now

st.set_page_config(page_title="Customer Support Assistant", page_icon="💬")
st.title("Customer Support Assistant")
st.caption("Training demonstration · Use fictional information only.")
PHONE = "1245120000"
QUESTIONS = ["How do I return my order?", "How can I track my order?", "Where is my parcel?", "How can I contact the support team?", "What is the exchange policy for my order?", "How long does a refund take?", "Can I cancel my order?", "I was charged twice", "How do I reset my password?", "What is my warranty period?"]
defaults = {"messages": [], "tickets": [], "handoff_issue": "", "form_open": False, "unresolved": 0, "negative_since": None, "feedback": {}, "last_language": "English", "timeout_offered": False}
config = load_chat_config()
sid = st.query_params.get("session")
try:
    sid = str(UUID(sid)) if sid else None
except (ValueError, TypeError):
    sid = None
if not sid:
    sid = str(uuid4())
    st.query_params["session"] = sid
if st.session_state.get("loaded_session_id") != sid:
    for key, value in defaults.items():
        st.session_state[key] = value.copy() if isinstance(value, (list, dict)) else value
    saved = load_session(sid, config["resume_hours"])
    if saved:
        updated, content = saved
        for key in defaults:
            if key in content:
                st.session_state[key] = content[key]
        if session_phase(updated, datetime.now(), config) == "resume":
            st.session_state.resume_notice = content.get("summary", "")
    st.session_state.loaded_session_id = sid

def persist():
    content = {key: st.session_state[key] for key in defaults}
    content["summary"] = build_conversation_summary(st.session_state.messages)
    save_session(sid, content, datetime.now())

with st.sidebar:
    st.subheader("Project overview")
    selected_language = st.selectbox("Reply language", LANGUAGES, key="hosted_reply_language")
    if st.button("Clear chat"):
        delete_session(sid)
        for key in defaults:
            if key != "tickets":
                value = defaults[key]
                st.session_state[key] = value.copy() if isinstance(value, (list, dict)) else value
        persist()
        st.rerun()


if st.session_state.get("resume_notice"):
    st.info("Conversation resumed. " + st.session_state.pop("resume_notice"))
if st.session_state.negative_since and not st.session_state.timeout_offered:
    if datetime.now() - datetime.fromisoformat(st.session_state.negative_since) >= timedelta(minutes=15):
        st.session_state.timeout_offered = True
        issue = next((m["content"] for m in reversed(st.session_state.messages) if m["role"] == "user"), "")
        st.session_state.messages.append({"role": "assistant", "content": "Your complaint has remained unresolved for 15 minutes. Call support or request human support.", "contact_number": PHONE, "offer_handoff": True, "issue": issue})
        persist()
    elif not st.session_state.form_open:
        st_autorefresh(interval=60000, key="negative_timer")
for index, message in enumerate(st.session_state.messages):
    with st.chat_message(message["role"]):
        st.write(message["content"])
        for source in message.get("sources", []):
            with st.expander(f"Policy {source.get('policy_id', '')}"):
                st.write(source.get("policy_text", ""))
        if message["role"] == "assistant":
            if message.get("contact_number"):
                st.link_button(f"📞 Call support: {PHONE}", f"tel:{PHONE}")
            if message.get("offer_handoff"):
                if st.button("Request human support", key=f"handoff_{index}"):
                    st.session_state.handoff_issue = message.get("issue", "")
                    st.session_state.form_open = True
                    st.rerun()
            left, right = st.columns(2)
            for col, label in ((left, "Helpful"), (right, "Not helpful")):
                with col:
                    if st.button(label, key=f"feedback_{index}_{label}"):
                        st.session_state.feedback[str(index)] = label
                        persist()
                        st.rerun()
            if str(index) in st.session_state.feedback:
                st.caption("Thanks for your feedback.")
st.subheader("Common questions")
st.caption("Select a question to send it to the chat.")
columns = st.columns(2)
selected = None
for index, item in enumerate(QUESTIONS):
    with columns[index % 2]:
        if st.button(item, key=f"question_{index}", use_container_width=True):
            selected = item
question = st.chat_input("Ask about returns, delivery, payments, or your account") or selected
if question:
    previous = [m["content"] for m in st.session_state.messages if m["role"] == "user"][-10:]
    triage = analyze_message(question, st.session_state.messages)
    language = selected_language if selected_language != "Auto-detect" else triage.get("language", "English")
    language = "Hindi" if language == "Hinglish" else language
    if selected_language == "Auto-detect" and triage.get("language_confidence", 1) < config["language_confidence_threshold"]:
        language = st.session_state.last_language
    st.session_state.last_language = language
    sources = []
    handoff = False
    if is_resolved_text(question):
        st.session_state.unresolved = 0
        st.session_state.negative_since = None
        st.session_state.timeout_offered = False
        reply = "Thank you for confirming that your issue is resolved."
    else:
        st.session_state.unresolved += 1
        if triage["sentiment"] in {"negative", "frustrated", "sarcastic"} and not st.session_state.negative_since:
            st.session_state.negative_since = datetime.now().isoformat()
        handoff = triage["needs_human"] or st.session_state.unresolved >= 5 or st.session_state.timeout_offered
        if handoff:
            reason = triage.get("reason") or "Repeated unresolved messages"
            reply = handoff_text(reason, language) + f" {PHONE}"
        else:
            try:
                with st.spinner("Finding relevant policies…"):
                    sources = search_policies(contextualize_question(question, previous))
                    if sources:
                        source = sources[0]
                        reply = localized_policy(source, language) + f" ({source['policy_id']} · {source.get('section', 'Policy')})"
                    else:
                        reply = generate_answer(question, [], response_language="English")
            except Exception:
                reply = "The policy service could not complete this request. Please try again."
    st.session_state.messages.extend([{"role": "user", "content": question}, {"role": "assistant", "content": reply, "sources": sources, "contact_number": PHONE if handoff else None, "offer_handoff": handoff, "issue": question if handoff else ""}])
    persist()
    st.rerun()
if st.session_state.messages:
    st.caption(f"Unresolved chat messages: {st.session_state.unresolved}")
    left, right = st.columns(2)
    with left:
        if st.button("My issue is resolved", use_container_width=True):
            st.session_state.unresolved = 0
            st.session_state.negative_since = None
            st.session_state.timeout_offered = False
            st.session_state.form_open = False
            for message in st.session_state.messages:
                message["offer_handoff"] = False
            persist()
            st.rerun()
    with right:
        if st.button("My issue is not resolved yet", use_container_width=True):
            issue = next((m["content"] for m in reversed(st.session_state.messages) if m["role"] == "user"), "")
            st.session_state.messages.append({"role": "assistant", "content": "Call support or request human support.", "contact_number": PHONE, "offer_handoff": True, "issue": issue})
            persist()
            st.rerun()
if st.session_state.form_open:
    st.subheader("Request human support")
    st.caption("Use fictional details for this demonstration.")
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
            priority, points, _ = calculate_priority(severity, urgency, impact, waiting, analyze_message(issue)["sentiment"])
            due = calculate_due_time(priority, business_now())
            tid = len(st.session_state.tickets) + 1
            st.session_state.tickets.append({"id": tid, "customer": name.strip(), "contact": contact.strip(), "order": order.strip(), "product": product.strip(), "evidence": mask_sensitive_data(evidence.strip()), "issue": mask_sensitive_data(issue), "priority": priority, "due": str(due), "status": "Open", "preview": analysis.get("preview_bytes") if analysis else None, "ocr": analysis.get("masked_text", "") if analysis else ""})
            st.session_state.form_open = False
            ticket = st.session_state.tickets[-1]
            ticket["created_at"] = business_now().isoformat()
            ticket["agent"] = ticket_assignment(ticket["issue"], priority, st.session_state.tickets[:-1])
            inbox_id = queue_ticket(sid, ticket)
            st.session_state.messages.append({"role": "assistant", "content": f"Support request #{inbox_id} created. Priority: {priority}."})
            persist()
            st.rerun()

from hosted_workspace import ticket_assignment
for ticket in st.session_state.tickets:
    if "agent" not in ticket:
        ticket["agent"] = ticket_assignment(ticket["issue"], ticket["priority"], st.session_state.tickets)
        ticket["created_at"] = business_now().isoformat()
# Support workspace is available on a separate page.

# Customer ticket history for this session.
with st.sidebar:
    with st.expander("Recent tickets"):
        if not st.session_state.tickets:
            st.caption("No support requests in this chat yet.")
        else:
            for ticket in reversed(st.session_state.tickets):
                inbox_id, current = refresh_ticket_details(sid, ticket)
                with st.container(border=True):
                    st.markdown(f"**#{inbox_id} · {current.get('priority', 'Normal')} · {current.get('status', 'Open')}**")
                    for label, key in (("Customer", "customer"), ("Contact", "contact"),
                                       ("Order", "order"), ("Product", "product"),
                                       ("Issue", "issue"), ("Assigned", "agent"),
                                       ("Created", "created_at"), ("Due", "due")):
                        st.text(f"{label}: {current.get(key) or 'Not provided'}")
                    if current.get("evidence"):
                        st.text(f"Evidence: {current['evidence']}")
                    if current.get("preview"):
                        st.image(base64.b64decode(current["preview"]), caption="Redacted attachment preview")
