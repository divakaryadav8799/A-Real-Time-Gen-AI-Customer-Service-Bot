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
