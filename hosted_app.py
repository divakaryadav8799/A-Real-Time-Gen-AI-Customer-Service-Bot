"""Public, read-only demonstration of the customer support assistant."""

import streamlit as st

from langchain_helper import contextualize_question, generate_answer, search_policies
from triage_helper import analyze_message


st.set_page_config(page_title="Customer Support Assistant", page_icon="💬")
st.title("Customer Support Assistant")
st.caption("Public demonstration · Sample policies only. Please do not enter personal information.")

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

question = st.chat_input("Ask about returns, delivery, payments or an account")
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
