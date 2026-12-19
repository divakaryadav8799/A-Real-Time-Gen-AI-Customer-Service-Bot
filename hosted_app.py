"""Public demonstration of the customer support assistant."""
import streamlit as st
from langchain_helper import contextualize_question, generate_answer, search_policies
from triage_helper import analyze_message

st.set_page_config(page_title="Customer Support Assistant", page_icon="💬")
st.title("Customer Support Assistant")
st.caption("Public demonstration · Sample policies only. Please do not enter personal information.")

COMMON_QUESTIONS = [
    "How do I return my order?",
    "How can I track my order?",
    "Where is my parcel?",
    "How can I contact the support team?",
    "What is the exchange policy for my order?",
    "How long does a refund take?",
    "Can I cancel my order?",
    "I was charged twice",
    "How do I reset my password?",
    "What is my warranty period?",
]

if "demo_messages" not in st.session_state:
    st.session_state.demo_messages = []

if st.button("Clear chat"):
    st.session_state.demo_messages = []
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
                reply = "This issue needs review by a human support agent. This public demo cannot create a ticket."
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
