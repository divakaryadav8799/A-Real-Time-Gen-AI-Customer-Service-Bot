"""Public customer support demonstration with session-only tickets."""
import streamlit as st
from langchain_helper import contextualize_question, generate_answer, search_policies
from triage_helper import analyze_message

st.set_page_config(page_title="Customer Support Assistant", page_icon="💬")
st.title("Customer Support Assistant")
st.caption("Public demonstration · Sample policies only. Please do not enter personal information.")

COMMON_QUESTIONS = [
    "How do I return my order?", "How can I track my order?", "Where is my parcel?",
    "How can I contact the support team?", "What is the exchange policy for my order?",
    "How long does a refund take?", "Can I cancel my order?", "I was charged twice",
    "How do I reset my password?", "What is my warranty period?",
]

for key, default in {"demo_messages": [], "demo_tickets": [], "handoff_issue": "", "show_handoff": False}.items():
    if key not in st.session_state:
        st.session_state[key] = default

if st.button("Clear chat"):
    st.session_state.demo_messages = []
    st.session_state.show_handoff = False
    st.session_state.handoff_issue = ""
    st.session_state.pop("ticket_confirmation", None)
    st.rerun()

for message in st.session_state.demo_messages:
    with st.chat_message(message["role"]):
        st.write(message["content"])
        for source in message.get("sources", []):
            with st.expander(f"Policy {source.get('policy_id', '')}"):
                st.write(source.get("policy_text", ""))

selected_question = None
if not st.session_state.demo_messages:
    st.subheader("Common questions")
    st.caption("Select a question to send it to the chat.")
    columns = st.columns(2)
    for index, common_question in enumerate(COMMON_QUESTIONS):
        with columns[index % 2]:
            if st.button(common_question, key=f"common_{index}", use_container_width=True):
                selected_question = common_question

question = st.chat_input("Ask about returns, delivery, payments or an account") or selected_question
if question:
    previous = [m["content"] for m in st.session_state.demo_messages if m["role"] == "user"][-10:]
    st.session_state.demo_messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.write(question)
    with st.chat_message("assistant"):
        try:
            triage = analyze_message(question)
            if triage.get("needs_human"):
                reply = "This issue needs human review. Select Request human support to prepare a demo ticket."
                st.session_state.handoff_issue = question
                sources = []
            else:
                retrieval_question = contextualize_question(question, previous)
                with st.spinner("Finding relevant policies…"):
                    sources = search_policies(retrieval_question)
                    reply = generate_answer(question, sources, response_language=triage.get("language", "English"))
            st.write(reply)
            for source in sources:
                with st.expander(f"Policy {source.get('policy_id', '')}"):
                    st.write(source.get("policy_text", ""))
        except Exception:
            reply = "The policy service could not complete this request. Please try again."
            sources = []
            st.warning(reply)
    st.session_state.demo_messages.append({"role": "assistant", "content": reply, "sources": sources})

if st.session_state.handoff_issue:
    if st.button("Request human support"):
        st.session_state.show_handoff = True

if st.session_state.show_handoff:
    st.subheader("Support request")
    st.caption("Use fictional details only. Demo tickets remain in this browser session.")
    with st.form("support_request"):
        name = st.text_input("Customer name")
        order = st.text_input("Order ID", placeholder="e.g. ORD123")
        product = st.text_input("Product", placeholder="e.g. Sample item")
        issue = st.text_area("Issue summary", value=st.session_state.handoff_issue)
        submitted = st.form_submit_button("Send support request")
    if submitted:
        if not all(value.strip() for value in (name, order, product, issue)):
            st.error("Please complete all fields.")
        else:
            ticket_id = len(st.session_state.demo_tickets) + 1
            st.session_state.demo_tickets.append({"id": ticket_id, "name": name.strip(), "order": order.strip(), "product": product.strip(), "issue": issue.strip(), "status": "Open"})
            st.session_state.show_handoff = False
            st.session_state.handoff_issue = ""
            st.session_state.ticket_confirmation = ticket_id
            st.rerun()

if "ticket_confirmation" in st.session_state:
    st.success(f"Demo ticket #{st.session_state.ticket_confirmation} created for this session.")
if st.session_state.demo_tickets:
    with st.expander("Recent demo tickets"):
        for ticket in reversed(st.session_state.demo_tickets):
            st.write(f"#{ticket['id']} · {ticket['status']} · {ticket['order']}")
            st.write(ticket["issue"])
