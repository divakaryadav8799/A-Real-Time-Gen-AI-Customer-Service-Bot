import re
import logging
from concurrent.futures import TimeoutError as FutureTimeout
from uuid import UUID, uuid4
import streamlit as st
from streamlit_autorefresh import st_autorefresh
from datetime import datetime, timedelta
import base64
from sla_helper import sla_details
from priority_helper import calculate_priority
from api_client import SupportAPIError, ask_support_chat, submit_support_ticket
from ticket_helper import (
    classify_issue_group,
    clear_demo_tickets,
    get_recent_tickets,
    get_ticket_attachment_path,
    initialize_database,
)
from triage_helper import analyze_message, mask_sensitive_data, is_resolved_text
from workflow_events import record_event
from session_helper import (
    build_conversation_summary,
    cleanup_expired_chat_sessions,
    delete_chat_session,
    initialize_session_store,
    load_chat_config,
    load_chat_session,
    save_chat_session,
    session_phase,
)
from attachment_helper import AttachmentError, submit_attachment_analysis
from langchain_helper import (
    detect_policy_id,
    contextualize_question,
    extract_order_id,
    is_support_contact_question,
    translate_answer,
)


# Demo contact number; replace this value when the company number is available.
SUPPORT_PHONE = "1245120000"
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


def is_resolution_message(message):
    return is_resolved_text(message)


def support_contact_reply(_question):
    """Return the support contact; reply translation runs later."""
    return f"You can call the support team at {SUPPORT_PHONE}."


def apply_sentiment_tone(reply, triage):
    """Add an empathetic opening without changing policy facts."""
    sentiment = triage.get("sentiment")
    if sentiment not in {"negative", "frustrated", "sarcastic", "urgent"}:
        return reply

    lowered_reply = reply.casefold()
    if any(word in lowered_reply for word in ("sorry", "maaf kijiye", "samajh gaya", "siento", "désolé")):
        return reply

    language = triage.get("language", "English")
    if language == "Hindi":
        if sentiment == "urgent":
            opening = "मैं समझता हूँ कि यह जरूरी है। "
        else:
            opening = "इस अनुभव के लिए मुझे खेद है। "
    elif language == "Spanish":
        opening = "Entiendo que esto es urgente. " if sentiment == "urgent" else "Siento que esta experiencia haya sido frustrante. "
    elif language == "French":
        opening = "Je comprends que c’est urgent. " if sentiment == "urgent" else "Je suis désolé que cette expérience soit frustrante. "
    else:
        opening = "I understand this is urgent. " if sentiment == "urgent" else "I’m sorry this experience has been frustrating. "

    return opening + reply


def _extract_customer_name(messages):
    text = "\n".join(message.get("content", "") for message in messages)
    patterns = (
        r"\bmy name is\s+([A-Za-z][A-Za-z'-]*(?:\s+(?!and\b|but\b|i\b)[A-Za-z][A-Za-z'-]*)?)",
        r"\bmera naam\s+([A-Za-z][A-Za-z'-]*)",
    )
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            return match.group(1).strip(" .,!?:;")
    return ""


def _extract_contact_details(messages):
    text = "\n".join(message.get("content", "") for message in messages)
    email = re.search(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", text, re.I)
    if email:
        return email.group(0)

    phone = re.search(
        r"(?i)\b(?:phone|mobile|contact number|call me at)\b"
        r"\s*(?:is|:|=)?\s*(\+?[\d][\d\s().-]{7,}\d)",
        text,
    )
    return phone.group(1).strip() if phone else ""


def _extract_product(messages):
    """Prefill the handoff form with products explicitly named in chat."""
    product_names = (
        "washing machine", "refrigerator", "headphones", "smartphone",
        "television", "laptop", "tablet", "camera", "fridge", "phone", "tv",
    )
    text = "\n".join(message.get("content", "") for message in messages).casefold()
    for product in product_names:
        if re.search(rf"\b{re.escape(product)}\b", text):
            return product.title()
    match = re.search(
        r"\b(?:product|item|device)\s*(?:is|:|=)\s*([A-Za-z0-9][A-Za-z0-9 -]{1,40})",
        text,
        flags=re.IGNORECASE,
    )
    return re.split(r"[,.;!?\n]", match.group(1))[0].strip() if match else ""


def _extract_evidence(messages):
    """Prefill explicitly labeled evidence and error codes from chat."""
    text = "\n".join(message.get("content", "") for message in messages)
    error_code = re.search(r"\b(?:error|code)\s*(?:code)?\s*[:#=-]?\s*([A-Z0-9-]{2,})\b", text, re.I)
    if error_code:
        return f"Customer mentioned error/code: {error_code.group(1)}"
    evidence = re.search(r"(?i)\bevidence\s*[:=]\s*([^\n.!?]+)", text)
    return evidence.group(1).strip() if evidence else ""


def open_chat_handoff_form():
    """Build a handoff draft from recent chat and request missing details."""
    user_messages = [
        message
        for message in st.session_state.messages
        if message.get("role") == "user"
    ][-10:]

    if not user_messages:
        return

    latest_message = user_messages[-1]
    issue_group = classify_issue_group(latest_message.get("content", ""))
    if issue_group == "other":
        issue_group = next(
            (
                classify_issue_group(message.get("content", ""))
                for message in reversed(user_messages[:-1])
                if classify_issue_group(message.get("content", "")) != "other"
            ),
            "other",
        )
    if issue_group == "other":
        topic_context = [latest_message]
    else:
        topic_start = max(
            index
            for index, message in enumerate(user_messages)
            if classify_issue_group(message.get("content", "")) == issue_group
        )
        topic_context = []
        for message in user_messages[topic_start:]:
            message_group = classify_issue_group(message.get("content", ""))
            if message_group not in {issue_group, "other"}:
                break
            topic_context.append(message)

    if issue_group == "other":
        related_messages = [latest_message]
    else:
        related_messages = [
            message
            for message in topic_context
            if classify_issue_group(message.get("content", "")) == issue_group
        ]

    related_text = [
        mask_sensitive_data(message.get("content", "")).strip()[:300]
        for message in related_messages
    ]
    summary = "\n".join(f"- {line}" for line in related_text if line)
    latest_triage = latest_message.get("triage", {})
    if latest_triage.get("reason"):
        summary += f"\nEscalation reason: {latest_triage['reason']}"

    order_id = "N/A"
    for message in reversed(topic_context):
        detected_order = extract_order_id(message.get("content", ""))
        if detected_order:
            order_id = detected_order
            break

    attachment_message = next(
        (
            message for message in reversed(topic_context)
            if (message.get("attachment_analysis") or {}).get("status") == "ok"
        ),
        None,
    )
    attachment = attachment_message.get("attachment_analysis", {}) if attachment_message else {}
    if order_id == "N/A":
        order_id = attachment.get("fields", {}).get("order_id", "N/A")
    attachment_text = attachment.get("masked_text", "")[:1200].strip()
    attachment_evidence = (
        f"Masked attachment OCR ({attachment.get('file_type', 'file')}):\n{attachment_text}"
        if attachment_text else ""
    )
    evidence_parts = [part for part in (_extract_evidence(topic_context), attachment_evidence) if part]

    st.session_state.handoff_draft = {
        "customer_name": _extract_customer_name(user_messages),
        "contact_details": _extract_contact_details(topic_context),
        "order_id": order_id if order_id != "N/A" else "",
        "product": _extract_product(topic_context),
        "issue": summary,
        "evidence": "\n\n".join(evidence_parts),
        "attachment_type": attachment.get("file_type", ""),
        "attachment_preview_bytes": attachment.get("preview_bytes"),
        "issue_group": issue_group,
        "priority": "Urgent" if latest_triage.get("needs_human") else "High",
        "unrelated_topics_omitted": len(related_messages) < len(user_messages),
    }
    st.session_state.handoff_form_version += 1
    st.session_state.handoff_form_open = True


def submit_chat_handoff_ticket(
    customer_name, contact_details, order_id, product, issue, evidence,
    attachment_analysis=None,
):
    """Send the validated handoff to the authenticated local ticket API."""
    draft = st.session_state.handoff_draft
    if attachment_analysis:
        fields = attachment_analysis.get("fields", {})
        draft["attachment_type"] = attachment_analysis.get("file_type", "")
        draft["attachment_preview_bytes"] = attachment_analysis.get("preview_bytes")
        ocr_text = attachment_analysis.get("masked_text", "")[:1200].strip()
        if ocr_text:
            evidence = "\n\n".join(
                part for part in (
                    evidence.strip(),
                    f"Masked attachment OCR ({draft['attachment_type']}):\n{ocr_text}",
                ) if part
            )
        if order_id.strip().casefold() == "n/a" and fields.get("order_id"):
            order_id = fields["order_id"]
        if product.strip().casefold() == "n/a" and fields.get("product"):
            product = fields["product"]

    safe_issue = mask_sensitive_data(issue.strip())
    safe_evidence = mask_sensitive_data(evidence.strip())
    priority = draft.get("priority", "High")
    preview_bytes = draft.get("attachment_preview_bytes")
    payload = {
        "customer_name": customer_name.strip(),
        "contact_details": contact_details.strip(),
        "order_id": order_id.strip(),
        "product": product.strip(),
        "issue": safe_issue,
        "evidence": safe_evidence,
        "priority": priority,
        "issue_group": draft.get("issue_group") or "other",
        "attachment_type": draft.get("attachment_type", ""),
        "redacted_preview_base64": (
            base64.b64encode(preview_bytes).decode("ascii")
            if preview_bytes else None
        ),
    }
    try:
        result = submit_support_ticket(payload)
    except SupportAPIError as error:
        st.error(f"The support request could not be sent: {error}")
        return

    ticket_id = result["ticket_id"]
    if result.get("duplicate") and not payload.get("confirm_merge_ticket_id"):
        st.session_state.pending_duplicate = {"ticket_id": ticket_id, "payload": payload}
        st.session_state.handoff_form_open = False
        return
    if result.get("duplicate"):
        message = (
            f"An open demo ticket #{ticket_id} already exists for this issue. "
            "You can check its status under Recent tickets."
        )
    else:
        message = (
            f"Your request was saved as demo ticket #{ticket_id}. "
            "It has not been sent to a company support team."
        )

    st.session_state.human_handoff_requested = True
    st.session_state.handoff_form_open = False
    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": message,
            "sources": [],
            "feedback_enabled": True,
        }
    )


def render_attachment_evidence(analysis):
    """Show masked OCR fields in chat without storing uploaded file bytes."""
    if not analysis:
        return
    with st.expander("Attachment evidence (masked)"):
        if analysis.get("fields"):
            st.json(analysis["fields"])
        else:
            st.caption("No structured fields could be extracted with confidence.")
        if analysis.get("masked_text"):
            st.text(analysis["masked_text"])
        st.caption(f"OCR confidence estimate: {analysis.get('confidence', 0)}%")


def render_answer_feedback(message_index):
    """Store Helpful/Not helpful feedback for each assistant response."""
    message = st.session_state.messages[message_index]
    if not message.get("feedback_enabled"):
        return

    saved_feedback = message.get("feedback")
    if saved_feedback is None:
        helpful_column, not_helpful_column = st.columns(2)
        with helpful_column:
            if st.button(
                "👍 Helpful",
                key=f"feedback_helpful_{message_index}",
                use_container_width=True,
            ):
                st.session_state.messages[message_index]["feedback"] = "helpful"
                st.rerun()
        with not_helpful_column:
            if st.button(
                "👎 Not helpful",
                key=f"feedback_not_helpful_{message_index}",
                use_container_width=True,
            ):
                st.session_state.messages[message_index]["feedback"] = "not_helpful"
                st.rerun()
    elif saved_feedback == "helpful":
        st.caption("Thanks for your feedback!")
    else:
        st.caption(
            "Thanks for letting us know. If the issue is still unresolved, "
            "select ‘My issue is not resolved yet’ below."
        )


def needs_clarification(question, has_previous_user_message):
    """Request clarification when a message is too vague without context."""
    text = " ".join(question.casefold().strip().split())
    text = text.rstrip("?!., ")

    unclear_messages = {
        "help",
        "issue",
        "problem",
        "i have a problem",
        "there is a problem",
        "not working",
        "it is not working",
        "urgent",
        "problem hai",
        "help chahiye",
        "kaam nahi kar raha",
        "kaam nahi kar rha",
        "issue hai",
    }

    return (
        not has_previous_user_message
        and text in unclear_messages
    )


def escalate_unresolved_negative_chat():
    """Offer a human handoff after a negative chat remains unresolved for 15 minutes."""
    started_at = st.session_state.get("negative_since")

    if (
        not started_at
        or st.session_state.get("negative_timeout_escalated", False)
        or datetime.now() - started_at < timedelta(minutes=15)
    ):
        return

    latest_negative_message = next(
        (
            message
            for message in reversed(st.session_state.messages)
            if message.get("role") == "user"
            and (message.get("triage") or {}).get("sentiment") in {"negative", "frustrated", "sarcastic"}
        ),
        None,
    )

    if not latest_negative_message:
        return

    triage = latest_negative_message.setdefault("triage", {})
    triage["needs_human"] = True
    triage["reason"] = "Negative complaint unresolved for 15 minutes"
    st.session_state["negative_timeout_escalated"] = True
    record_event(
        "escalation_suggested",
        reason="Negative complaint unresolved for 15 minutes",
        trigger="negative_timeout",
        sentiment="frustrated",
        issue_group=triage.get("intent", "unknown"),
        conversation_summary=mask_sensitive_data(latest_negative_message.get("content", ""))[:300],
    )

    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": (
                "Your complaint has remained unresolved for 15 minutes. "
                f"Call human support at {SUPPORT_PHONE}, or select "
                "‘Request human support’ below to submit a demo ticket."
            ),
            "sources": [],
            "contact_number": SUPPORT_PHONE,
            "offer_handoff": True,
            "feedback_enabled": True,
        }
    )


st.set_page_config(
    page_title="Customer Support Assistant",
    page_icon="💬",
)

st.title("💬 Customer Support Assistant")
st.caption("FICTIONAL TRAINING DATA — NOT A REAL COMPANY POLICY")

initialize_database()
initialize_session_store()
chat_config = load_chat_config()
if not st.session_state.get("_expired_sessions_cleaned", False):
    cleanup_expired_chat_sessions(chat_config["resume_hours"])
    st.session_state._expired_sessions_cleaned = True
supported_languages = chat_config["supported_languages"]

chat_id = st.query_params.get("chat_id")
try:
    chat_id = str(UUID(str(chat_id)))
except (ValueError, TypeError, AttributeError):
    chat_id = str(uuid4())
    st.query_params["chat_id"] = chat_id
    st.rerun()

if st.session_state.get("_loaded_chat_session_id") != chat_id:
    saved_chat = load_chat_session(chat_id)
    if saved_chat:
        now = datetime.now()
        last_activity = saved_chat["updated_at"]
        if last_activity.tzinfo is not None:
            last_activity = last_activity.replace(tzinfo=None)
        inactive_for = now - last_activity
        if session_phase(last_activity, now, chat_config) == "expired":
            delete_chat_session(chat_id)
            chat_id = str(uuid4())
            st.query_params["chat_id"] = chat_id
            saved_chat = None
            st.rerun()
        st.session_state.messages = saved_chat["messages"]
        st.session_state._last_activity_at = last_activity
        st.session_state.last_detected_language = saved_chat.get("last_language") or "English"
        st.session_state.session_resume_summary = (
            saved_chat.get("summary")
            if session_phase(last_activity, now, chat_config) == "resume"
            else None
        )
        st.session_state._session_idle_notice_shown = bool(
            st.session_state.session_resume_summary
        )
    else:
        st.session_state.messages = [
            {
                "role": "assistant",
                "content": (
                    "Welcome. I can help with questions about our sample "
                    "support policies. What would you like to know?"
                ),
                "sources": [],
            }
        ]
        st.session_state._last_activity_at = datetime.now()
        st.session_state.last_detected_language = "English"
        st.session_state.session_resume_summary = None
        st.session_state._session_idle_notice_shown = False
    st.session_state._loaded_chat_session_id = chat_id

if not hasattr(st.session_state, "last_detected_language"):
    st.session_state.last_detected_language = "English"

last_activity = st.session_state.get("_last_activity_at", datetime.now())
if session_phase(last_activity, datetime.now(), chat_config) == "expired":
    delete_chat_session(chat_id)
    st.query_params["chat_id"] = str(uuid4())
    st.session_state.pop("_loaded_chat_session_id", None)
    st.rerun()

if (
    datetime.now() - last_activity
    >= timedelta(minutes=chat_config["inactivity_minutes"])
    and st.session_state.messages
    and not st.session_state.get("_session_idle_notice_shown", False)
):
    st.session_state.session_resume_summary = build_conversation_summary(
        st.session_state.messages
    )
    st.session_state._session_idle_notice_shown = True

if st.session_state.get("session_resume_summary"):
    st.info(
        "Your previous chat has been restored. You can continue where "
        f"you left off. Summary: {st.session_state.session_resume_summary}"
    )
    st.session_state.session_resume_summary = None

if "negative_since" not in st.session_state:
    st.session_state.negative_since = None
    for saved_message in reversed(st.session_state.messages):
        if saved_message.get("resolved"):
            break
        if (saved_message.get("triage") or {}).get("sentiment") in {"negative", "frustrated", "sarcastic"}:
            try:
                st.session_state.negative_since = datetime.fromisoformat(saved_message["created_at"])
            except (KeyError, TypeError, ValueError):
                pass

if "negative_timeout_escalated" not in st.session_state:
    st.session_state.negative_timeout_escalated = False

if "support_message_count" not in st.session_state:
    st.session_state.support_message_count = 0

if "support_contact_shown" not in st.session_state:
    st.session_state.support_contact_shown = False

if "human_handoff_requested" not in st.session_state:
    st.session_state.human_handoff_requested = False

if "handoff_form_open" not in st.session_state:
    st.session_state.handoff_form_open = False

if "handoff_form_version" not in st.session_state:
    st.session_state.handoff_form_version = 0

if "handoff_draft" not in st.session_state:
    st.session_state.handoff_draft = {}

pending_handoff_future = st.session_state.get("pending_handoff_attachment_future")
if pending_handoff_future:
    if pending_handoff_future.done():
        try:
            analysis = pending_handoff_future.result()
            if analysis.get("status") != "ok":
                st.session_state.handoff_attachment_error_message = (
                    analysis.get("message")
                    or "The attachment could not be read clearly. Check it and upload again."
                )
                st.session_state.handoff_attachment_error = True
            else:
                values = st.session_state.pending_handoff_ticket_values
                submit_chat_handoff_ticket(**values, attachment_analysis=analysis)
        except AttachmentError as error:
            st.session_state.handoff_attachment_error_message = str(error)
            st.session_state.handoff_attachment_error = True
        except Exception:
            st.session_state.handoff_attachment_error_message = "Attachment processing failed. Please upload it again."
            st.session_state.handoff_attachment_error = True
        st.session_state.pop("pending_handoff_attachment_future", None)
        st.session_state.pop("pending_handoff_ticket_values", None)
        st.rerun()
    else:
        st.info("The support request attachment is processing in the background...")
        st_autorefresh(interval=1000, key="handoff_attachment_queue_refresh")
        st.stop()

if "latest_order_id" not in st.session_state:
    st.session_state.latest_order_id = None
    for old_message in reversed(st.session_state.messages):
        if old_message.get("role") == "user":
            saved_order_id = extract_order_id(old_message.get("content", ""))
            if saved_order_id:
                st.session_state.latest_order_id = saved_order_id
                break

escalate_unresolved_negative_chat()

with st.sidebar:
    st.header("Overview")

    language_options = ["Auto-detect"] + supported_languages
    saved_language = st.query_params.get("reply_language", "Auto-detect")
    if saved_language not in language_options:
        saved_language = "Auto-detect"
    selected_language = st.selectbox(
        "Reply language",
        language_options,
        index=language_options.index(saved_language),
        key="reply_language_selector",
        help="Auto-detect identifies the language of each message. You can also select a reply language manually.",
    )
    st.query_params["reply_language"] = selected_language

    with st.expander("Recent tickets"):
        tickets = get_recent_tickets()

        if tickets:
            for ticket in tickets:
                assigned_agent = (
                    ticket.get("assigned_agent") or "Unassigned"
                )
                sla_status = ticket.get("sla_status") or "ON TRACK"
                due_at = ticket.get("due_at") or "Not calculated"

                st.caption(
                    f"#{ticket['ticket_id']} · {ticket['priority']} · "
                    f"{ticket['status']} · Agent: {assigned_agent} · "
                    f"SLA: {sla_status}"
                )
                st.caption(
                    f"Customer: {ticket.get('customer_name') or 'N/A'} · "
                    f"Order: {ticket.get('order_id') or 'N/A'} · "
                    f"Product: {ticket.get('product') or 'N/A'}"
                )
                if ticket.get("contact_details"):
                    st.caption(f"Contact: {ticket['contact_details']}")
                issue_group = (
                    ticket.get("issue_group") or "other"
                ).replace("_", " ").title()
                st.caption(f"Issue group: {issue_group}")
                if ticket.get("evidence"):
                    st.caption(f"Evidence: {ticket['evidence']}")
                if ticket.get("attachment_type"):
                    st.caption(f"Attachment: redacted {ticket['attachment_type']} preview")
                preview_path = get_ticket_attachment_path(ticket.get("attachment_path"))
                if preview_path:
                    st.image(str(preview_path), caption="Redacted attachment preview", width=250)
                st.caption(f"Created: {ticket.get('created_at') or 'Unknown'} · Due: {due_at}")
                if ticket.get("created_at"):
                    details = sla_details(ticket["priority"], datetime.fromisoformat(ticket["created_at"]))
                    st.caption(f"Target: {details['target_hours']} business hours · {details['timezone']}")
                st.write(ticket["issue"])

                if ticket.get("escalation_reason"):
                    st.error(
                        "Automatic escalation: "
                        f"{ticket['escalation_reason']}"
                    )

                if sla_status == "WARNING":
                    st.warning(
                        "75% of this ticket’s SLA time has elapsed."
                    )
                elif sla_status == "BREACHED":
                    st.error("This ticket has breached its SLA.")
        else:
            st.write("There are no tickets yet.")

    if "tickets_clear_notice" in st.session_state:
        st.success(st.session_state.pop("tickets_clear_notice"))

    if st.button("Clear tickets"):
        deleted_count = clear_demo_tickets()
        st.session_state.human_handoff_requested = False
        st.session_state.tickets_clear_notice = (
            f"Cleared {deleted_count} demo ticket(s)."
        )
        st.rerun()

    if st.button("Clear chat"):
        delete_chat_session(chat_id)
        st.query_params["chat_id"] = str(uuid4())
        st.session_state.pop("_loaded_chat_session_id", None)
        st.session_state.pop("reply_language_selector", None)
        st.session_state.negative_since = None
        st.session_state.negative_timeout_escalated = False
        st.session_state.latest_order_id = None
        st.session_state.support_message_count = 0
        st.session_state.support_contact_shown = False
        st.session_state.human_handoff_requested = False
        st.session_state.handoff_form_open = False
        st.session_state.handoff_draft = {}
        st.session_state._session_idle_notice_shown = False
        st.rerun()


for message_index, message in enumerate(st.session_state.messages):
    with st.chat_message(message["role"]):
        st.write(message["content"])

        triage = message.get("triage")

        if triage:
            confidence = triage.get("confidence_score")
            confidence_label = (
                f"Rule confidence: {confidence:.0%} · "
                if isinstance(confidence, (int, float))
                else ""
            )
            st.caption(
                f"Support signal: {triage['sentiment']} · "
                f"{confidence_label}"
                f"Language: {triage.get('language', 'unknown')} · "
                f"Risk: {triage['risk_level']}"
            )

            if triage["needs_human"]:
                st.warning(
                    f"Human handoff suggested: "
                    f"{triage.get('reason', 'Human review needed')}. "
                    "Use the call or human-support request option below."
                )

        sources = message.get("sources", [])

        if sources:
            with st.expander("Retrieved policy sources"):
                for source in sources:
                    st.markdown(
                        f"**{source.get('title') or 'Policy'}** · `{source['policy_id']}`"
                    )
                    st.caption(
                        f"Section: {source.get('section', 'Policy')} · "
                        f"Version {source.get('version', '1')} · "
                        f"Region: {source.get('region', 'global')} · "
                        f"Effective: {source.get('effective_date', 'unknown')} · "
                        f"Expiry: {source.get('expiry_date') or 'none'}"
                    )
                    st.caption(source["policy_text"])

        render_attachment_evidence(message.get("attachment_analysis"))

        contact_number = message.get("contact_number")
        if contact_number:
            st.link_button(
                f"📞 Call support: {contact_number}",
                f"tel:{contact_number}",
                key=f"call_support_history_{message_index}",
            )

        if message.get("offer_handoff") and not st.session_state.human_handoff_requested:
            if st.button(
                "Request human support",
                key=f"request_handoff_history_{message_index}",
                help="Opens a support request form prefilled from this chat. Review the details before submitting.",
            ):
                open_chat_handoff_form()
                st.rerun()

        render_answer_feedback(message_index)


if st.session_state.support_message_count > 0:
    st.caption(
        f"Unresolved chat messages: {st.session_state.support_message_count}"
    )
    resolved_column, unresolved_column = st.columns(2)
    with resolved_column:
        if st.button(
            "My issue is resolved",
            key="mark_issue_resolved_chat",
            use_container_width=True,
        ):
            st.session_state.support_message_count = 0
            st.session_state.support_contact_shown = False
            st.session_state.human_handoff_requested = False
            st.session_state.negative_since = None
            st.session_state.negative_timeout_escalated = False
            st.session_state.handoff_form_open = False
            st.rerun()

    with unresolved_column:
        if st.button(
            "My issue is not resolved yet",
            key="mark_issue_unresolved_chat",
            use_container_width=True,
        ):
            st.session_state.support_message_count = max(
                5,
                st.session_state.support_message_count,
            )
            st.session_state.support_contact_shown = True
            st.session_state.human_handoff_requested = False
            st.session_state.messages.append(
                {
                    "role": "assistant",
                    "content": (
                        f"Understood. Call the support team at {SUPPORT_PHONE}, "
                        "or select ‘Request human support’ below to submit a "
                        "demo ticket from this chat."
                    ),
                    "sources": [],
                    "contact_number": SUPPORT_PHONE,
                    "offer_handoff": True,
                    "feedback_enabled": True,
                }
            )
            st.rerun()


if st.session_state.handoff_form_open:
    draft = st.session_state.handoff_draft
    form_version = st.session_state.handoff_form_version
    st.subheader("Request human support")
    if st.session_state.pop("handoff_attachment_error", None):
        st.error(st.session_state.pop("handoff_attachment_error_message", "Attachment processing failed."))
    st.caption(
        "The issue summary and order ID were prefilled from this chat. "
        "Review the customer, contact, and product fields before submitting. "
        "Enter N/A if the order ID or product is unknown."
    )
    st.info(
        "To include a screenshot in the ticket, select it in this form’s uploader "
        "and then choose Send support request. Only a file uploaded here will "
        "be attached to the ticket."
    )
    if draft.get("unrelated_topics_omitted"):
        st.info(
            "This chat also includes other topics. This ticket contains only the "
            "current issue; submit a separate request for another issue."
        )

    with st.form(f"human_support_request_form_{form_version}"):
        customer_name = st.text_input(
            "Customer name *",
            value=draft.get("customer_name", ""),
            key=f"handoff_customer_{form_version}",
        )
        contact_details = st.text_input(
            "Contact phone or email *",
            value=draft.get("contact_details", ""),
            key=f"handoff_contact_{form_version}",
        )
        order_id = st.text_input(
            "Order ID (or N/A) *",
            value=draft.get("order_id", ""),
            key=f"handoff_order_{form_version}",
        )
        product = st.text_input(
            "Product (or N/A) *",
            value=draft.get("product", ""),
            key=f"handoff_product_{form_version}",
        )
        issue_summary = st.text_area(
            "Issue summary *",
            value=draft.get("issue", ""),
            key=f"handoff_issue_{form_version}",
        )
        evidence = st.text_area(
            "Evidence or extra details (optional)",
            value=draft.get("evidence", ""),
            key=f"handoff_evidence_{form_version}",
        )
        handoff_attachment = st.file_uploader(
            "Attach screenshot, invoice, PDF, or product label (optional; max 10 MB)",
            type=["png", "jpg", "jpeg", "webp", "pdf"],
            key=f"handoff_attachment_{form_version}",
        )
        if draft.get("attachment_type"):
            st.caption(
                f"This request includes a redacted {draft['attachment_type']} preview "
                "and masked OCR evidence."
            )
            if draft.get("attachment_preview_bytes"):
                st.image(
                    draft["attachment_preview_bytes"],
                    caption="Redacted preview that will be saved with the ticket",
                    width=250,
                )
        urgent_default = draft.get("priority") == "Urgent"
        severity = st.selectbox("Severity", ["moderate", "high", "critical", "low"],
                                index=2 if urgent_default else 0)
        urgency = st.selectbox("Urgency", ["normal", "high", "low"],
                               index=1 if urgent_default else 0)
        impact = st.selectbox("Customer impact", ["single", "multiple", "widespread"])
        waiting = st.number_input("Minutes waiting", min_value=0, max_value=10080, value=0)
        latest_triage = next(
            ((m.get("triage") or {}) for m in reversed(st.session_state.messages)
             if m.get("role") == "user"), {}
        )
        priority, points, breakdown = calculate_priority(
            severity, urgency, impact, waiting, latest_triage.get("sentiment", "neutral")
        )
        draft["priority"] = priority
        st.caption(
            f"Issue group: {str(draft.get('issue_group', 'other')).replace('_', ' ').title()} · "
            f"Priority: {priority} · Score: {points} ({breakdown})"
        )
        submit_request = st.form_submit_button(
            "Send support request",
            use_container_width=True,
        )

    if submit_request:
        missing_fields = [
            label
            for label, value in (
                ("customer name", customer_name),
                ("contact phone/email", contact_details),
                ("order ID or N/A", order_id),
                ("product or N/A", product),
                ("issue summary", issue_summary),
            )
            if not value.strip()
        ]
        if missing_fields:
            st.error("Complete these required fields: " + ", ".join(missing_fields))
        else:
            looks_like_email = bool(
                re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", contact_details.strip())
            )
            phone_digits = re.sub(r"\D", "", contact_details)
            if not looks_like_email and len(phone_digits) < 7:
                st.error("Enter a valid phone number or email address.")
            else:
                attachment_analysis = None
                if handoff_attachment:
                    future = submit_attachment_analysis(
                        handoff_attachment,
                        f"{issue_summary} {order_id} {product} {evidence}",
                    )
                    try:
                        with st.spinner("Securely processing the ticket attachment..."):
                            attachment_analysis = future.result(timeout=30)
                    except FutureTimeout:
                        st.session_state.pending_handoff_attachment_future = future
                        st.session_state.pending_handoff_ticket_values = {
                            "customer_name": customer_name,
                            "contact_details": contact_details,
                            "order_id": order_id,
                            "product": product,
                            "issue": issue_summary,
                            "evidence": evidence,
                        }
                        st.info("Attachment processing is taking longer than 30 seconds and will continue in the background.")
                        st_autorefresh(interval=1000, key="handoff_attachment_queue_refresh")
                        st.stop()
                    except AttachmentError as error:
                        st.error(str(error))
                        st.stop()

                    if attachment_analysis.get("status") != "ok":
                        st.error(
                            attachment_analysis.get("message")
                            or "The attachment could not be read clearly. Check the file and upload it again."
                        )
                        st.stop()

                submit_chat_handoff_ticket(
                    customer_name,
                    contact_details,
                    order_id,
                    product,
                    issue_summary,
                    evidence,
                    attachment_analysis=attachment_analysis,
                )
                st.rerun()

    if st.button("Cancel support request", key=f"cancel_handoff_{form_version}"):
        st.session_state.handoff_form_open = False
        st.session_state.handoff_draft = {}
        st.rerun()


if st.session_state.get("pending_duplicate"):
    pending = st.session_state.pending_duplicate
    st.info(f"A matching open ticket #{pending['ticket_id']} exists. Review before merging.")
    if st.button("Merge with existing ticket"):
        payload = dict(pending["payload"])
        payload["confirm_merge_ticket_id"] = pending["ticket_id"]
        try:
            submit_support_ticket(payload)
        except SupportAPIError as error:
            st.error(str(error))
        else:
            st.session_state.pop("pending_duplicate", None)
            st.session_state.human_handoff_requested = True
            st.session_state.messages.append({"role": "assistant", "content": f"Your request was linked to ticket #{pending['ticket_id']}.", "sources": []})
            st.rerun()
    if st.button("Create separate ticket"):
        payload = dict(pending["payload"])
        payload["create_separate"] = True
        try:
            result = submit_support_ticket(payload)
        except SupportAPIError as error:
            st.error(str(error))
        else:
            st.session_state.pop("pending_duplicate", None)
            st.session_state.human_handoff_requested = True
            st.session_state.messages.append({"role": "assistant", "content": f"Your request was saved as ticket #{result['ticket_id']}.", "sources": []})
            st.rerun()

st.subheader("Common questions")
st.caption("Select a question to send it directly to the chat.")
question_columns = st.columns(2)
for question_index, suggested_question in enumerate(COMMON_QUESTIONS):
    with question_columns[question_index % 2]:
        if st.button(
            suggested_question,
            key=f"suggested_question_{question_index}",
            use_container_width=True,
        ):
            st.session_state.pending_question = suggested_question
            st.rerun()

typed_question = st.chat_input(
    "Ask about returns, delivery, payments, or your account"
)
if typed_question:
    st.session_state.pop("pending_question", None)
    question = typed_question
else:
    question = st.session_state.pop("pending_question", None)

attachment_analysis = None
attachment_error = None

if question:

    st.session_state.support_message_count += 1
    unresolved_turns = st.session_state.support_message_count
    resolved_by_customer = is_resolution_message(question)
    if resolved_by_customer:
        st.session_state.support_message_count = 0
        st.session_state.support_contact_shown = False
        st.session_state.human_handoff_requested = False
        st.session_state.negative_since = None
        st.session_state.negative_timeout_escalated = False
        st.session_state.handoff_form_open = False

    detected_order_id = extract_order_id(question)
    if not detected_order_id and attachment_analysis:
        detected_order_id = attachment_analysis.get("fields", {}).get("order_id")
    if detected_order_id:
        st.session_state.latest_order_id = detected_order_id

    previous_messages = st.session_state.messages[-10:]

    previous_user_messages = [
        message["content"]
        for message in previous_messages
        if message["role"] == "user"
    ]

    history_text = "\n".join(
        f"{message['role']}: {message['content']}"
        for message in previous_messages
    )

    retrieval_question = contextualize_question(question, previous_user_messages)

    triage = analyze_message(
        question,
        st.session_state.messages,
    )
    if triage.get("needs_human"):
        record_event(
            "escalation_suggested",
            reason=triage.get("reason"),
            trigger=triage.get("risk_level"),
            sentiment=triage.get("sentiment"),
            issue_group=triage.get("intent", "unknown"),
            conversation_summary=mask_sensitive_data(question)[:300],
        )

    selected_language = st.session_state.get(
        "reply_language_selector", "Auto-detect"
    )
    language_unclear = False
    if selected_language != "Auto-detect":
        response_language = selected_language
        triage["language"] = selected_language
        triage["language_confidence"] = 1.0
    else:
        response_language = triage.get("language", "English")
        language_confidence = triage.get("language_confidence", 0.0)
        is_greeting = triage.get("intent") == "greeting"
        if language_confidence < chat_config["language_confidence_threshold"] and not is_greeting:
            word_count = len(question.split())
            short_vague_messages = {
                "help", "issue", "problem", "urgent", "not working",
                "i have a problem", "there is a problem", "help chahiye",
                "problem hai", "kaam nahi kar raha",
            }
            normalized_question = " ".join(question.casefold().split())
            if (
                word_count <= 3
                or normalized_question in short_vague_messages
            ) and st.session_state.last_detected_language:
                response_language = st.session_state.last_detected_language
                triage["language"] = response_language
            else:
                language_unclear = True
        else:
            st.session_state.last_detected_language = response_language

    # Treat Romanized Hindi as Hindi so customer replies stay in one language.
    if response_language == "Hinglish":
        response_language = "Hindi"
        st.session_state.last_detected_language = "Hindi"

    triage["language"] = response_language

    if (
        triage["sentiment"] in {"negative", "frustrated", "sarcastic"}
        and st.session_state.negative_since is None
    ):
        st.session_state.negative_since = datetime.now()

    if triage["needs_human"]:
        st.session_state.negative_timeout_escalated = True

    clarification_needed = needs_clarification(
        question,
        has_previous_user_message=bool(previous_user_messages),
    )

    activity_at = datetime.now()
    st.session_state._last_activity_at = activity_at
    st.session_state._session_idle_notice_shown = False

    st.session_state.messages.append(
        {
            "role": "user",
            "content": question,
            "created_at": activity_at.isoformat(),
            "resolved": resolved_by_customer,
            "sources": [],
            "triage": triage,
            "attachment_analysis": attachment_analysis,
        }
    )

    with st.chat_message("user"):
        st.write(question)
        render_attachment_evidence(attachment_analysis)
        confidence = triage.get("confidence_score")
        confidence_label = (
            f"Rule confidence: {confidence:.0%} · "
            if isinstance(confidence, (int, float))
            else ""
        )
        st.caption(
            f"Support signal: {triage['sentiment']} · "
            f"{confidence_label}"
            f"Language: {triage.get('language', 'unknown')} · "
            f"Risk: {triage['risk_level']}"
        )

        if triage["needs_human"]:
            st.warning(
                f"Human handoff suggested: "
                f"{triage.get('reason', 'Human review needed')}. "
                    "Use the call or human-support request option below."
            )

    sources = []
    contact_number = None
    offer_handoff = False

    try:
        if resolved_by_customer:
            reply = (
                "Thanks for letting me know. I’m glad the issue is resolved. "
                "Send another message if you need help again."
            )

        elif unresolved_turns >= 5 and not st.session_state.support_contact_shown:
            reply = (
                "It looks like your issue is still unresolved. Call human "
                f"support at {SUPPORT_PHONE}, or select ‘Request human support’ "
                "below to submit a demo ticket from this chat. This is a demo "
                "number and must be replaced with the company’s official number."
            )
            contact_number = SUPPORT_PHONE
            offer_handoff = True
            st.session_state.support_contact_shown = True

        elif triage["needs_human"]:
            reply = (
                "A human support agent should review this issue. "
                f"Reason: {triage.get('reason', 'Human review needed')}. "
                f"Call {SUPPORT_PHONE}, or select ‘Request human support’ "
                "below to submit a demo ticket from this chat."
            )
            contact_number = SUPPORT_PHONE
            offer_handoff = True

        elif language_unclear:
            reply = (
                "I couldn't confidently identify the language. Please choose "
                f"{', '.join(supported_languages)} from the Reply language "
                "menu in the sidebar, then send your question again."
            )

        elif attachment_error:
            reply = f"Attachment processing failed: {attachment_error}"
        elif attachment_analysis and attachment_analysis.get("status") == "conflict":
            reply = (
                f"{attachment_analysis.get('message', 'The message and attachment do not match.')} "
                "Please verify the order ID or amount; these details are not confirmed yet."
            )
        elif attachment_analysis and attachment_analysis.get("status") == "unclear":
            reply = (
                attachment_analysis.get("message")
                or "I could not read the attachment clearly. Please send a sharper image or a text-based PDF."
            )
        elif (
            attachment_analysis
            and attachment_analysis.get("status") == "ok"
            and not detect_policy_id(retrieval_question)
        ):
            fields = attachment_analysis.get("fields", {})
            details = "; ".join(
                f"{key.replace('_', ' ').title()}: {value}"
                for key, value in fields.items()
            )
            reply = (
                "I read these details in the attachment: "
                + (details or "no clear order ID, date, amount, product, or error code")
                + ". Please verify this OCR result against the original file."
            )
        elif triage.get("ambiguous_intent") and triage.get("intent_confidence", 0) < chat_config["intent_confidence_threshold"]:
            reply = "I found more than one issue. Which one would you like to handle first?"
        elif clarification_needed:
            reply = (
                "I can help. Please share a little more detail: is the issue "
                "about a return, delivery, payment, or account?"
            )

        elif is_support_contact_question(question):
            reply = support_contact_reply(question)
            contact_number = SUPPORT_PHONE

        elif "exchange" in question.casefold() or "exchange" in retrieval_question.casefold():
            reply = (
                "The sample policy does not specify the order exchange process. "
                f"Call the support team at {SUPPORT_PHONE} for help."
            )
            contact_number = SUPPORT_PHONE

        else:
            with st.spinner("Searching the policy knowledge base..."):
                chat_result = ask_support_chat(
                    {
                        "question": question,
                        "retrieval_question": retrieval_question,
                        "conversation_history": history_text,
                        "order_id": st.session_state.latest_order_id,
                        "response_language": response_language,
                    }
                )
                sources = chat_result["sources"]

                if sources:
                    reply = chat_result["reply"]
                else:
                    if triage["sentiment"] in {"frustrated", "sarcastic"}:
                        reply = (
                            "I’m sorry the previous answer was not helpful. "
                            "I’d like to match your issue to the right policy. "
                            "Is it about delivery, returns, cancellation, "
                            "payments, an account, or a warranty?"
                        )
                    else:
                        reply = (
                            "I could not find a clear match in the policy knowledge base. "
                            "Please share whether the issue is about delivery, returns, "
                            "cancellation, payments, an account, or a warranty."
                        )

        if (
            attachment_analysis
            and attachment_analysis.get("status") == "ok"
            and detect_policy_id(retrieval_question)
        ):
            fields = attachment_analysis.get("fields", {})
            details = "; ".join(
                f"{key.replace('_', ' ').title()}: {value}"
                for key, value in fields.items()
            )
            if details:
                reply = f"Attachment OCR reading (please verify): {details}. {reply}"

        reply = apply_sentiment_tone(reply, triage)
        if not sources:
            reply = translate_answer(reply, response_language)

    except SupportAPIError as error:
        logging.warning("Local support API request failed: %s", error)
        sources = []
        reply = translate_answer(str(error), response_language)
    except Exception:
        logging.exception("Customer support response generation failed")
        sources = []
        reply = (
            "I couldn't process that request just now. Please try again, "
            "or contact the support team if the issue continues."
        )

    assistant_message = {
        "role": "assistant",
        "content": reply,
        "sources": sources,
        "contact_number": contact_number,
        "offer_handoff": offer_handoff,
        "feedback_enabled": True,
    }
    st.session_state.messages.append(assistant_message)
    save_chat_session(
        chat_id,
        st.session_state.messages,
        response_language,
        activity_at=activity_at,
    )

    with st.chat_message("assistant"):
        st.write(reply)

        if sources:
            with st.expander("Retrieved policy sources"):
                for source in sources:
                    st.markdown(
                        f"**{source.get('title') or 'Policy'}** · `{source['policy_id']}`"
                    )
                    st.caption(
                        f"Section: {source.get('section', 'Policy')} · "
                        f"Version {source.get('version', '1')} · "
                        f"Region: {source.get('region', 'global')} · "
                        f"Effective: {source.get('effective_date', 'unknown')} · "
                        f"Expiry: {source.get('expiry_date') or 'none'}"
                    )
                    st.caption(source["policy_text"])

        if contact_number:
            st.link_button(
                f"📞 Call support: {contact_number}",
                f"tel:{contact_number}",
                key=f"call_support_new_{len(st.session_state.messages)}",
            )

        if offer_handoff and not st.session_state.human_handoff_requested:
            if st.button(
                "Request human support",
                key=f"request_handoff_new_{len(st.session_state.messages)}",
                help="Opens a support request form prefilled from this chat. Review the details before submitting.",
            ):
                open_chat_handoff_form()
                st.rerun()

        render_answer_feedback(len(st.session_state.messages) - 1)

# Start the timer after the main script so a page refresh does not interrupt
# the current chat request while the model is generating an answer.
st_autorefresh(interval=60_000, key="ticket_sla_auto_refresh")

