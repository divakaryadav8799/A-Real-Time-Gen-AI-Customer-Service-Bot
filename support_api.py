"""Local REST API for policy chat answers and support handoff tickets."""

from contextlib import asynccontextmanager
import base64
import binascii
import hmac
import os
from pathlib import Path
import re
import secrets
import time

from workflow_events import record_event

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator
from langchain_helper import generate_answer, search_policies

from ticket_helper import (
    add_ticket_attachment,
    create_ticket,
    find_open_duplicate,
    initialize_database,
)
from triage_helper import mask_sensitive_data


PROJECT_FOLDER = Path(__file__).resolve().parent
API_TOKEN_FILE = PROJECT_FOLDER / "data" / "support_api.key"
MAX_PREVIEW_BYTES = 2 * 1024 * 1024
bearer_scheme = HTTPBearer(auto_error=False)


def _ensure_api_token():
    """Create a private local API key once; never print or return it in responses."""
    API_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(
            API_TOKEN_FILE,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
    except FileExistsError:
        token = API_TOKEN_FILE.read_text(encoding="utf-8").strip()
        if not token:
            raise RuntimeError("Local support API key file is empty.")
        return token

    token = secrets.token_urlsafe(32)
    with os.fdopen(descriptor, "w", encoding="utf-8") as token_file:
        token_file.write(token)
    return token


class TicketRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    customer_name: str = Field(min_length=1, max_length=120)
    contact_details: str = Field(min_length=3, max_length=254)
    order_id: str = Field(min_length=1, max_length=80)
    product: str = Field(min_length=1, max_length=120)
    issue: str = Field(min_length=4, max_length=4000)
    evidence: str = Field(default="", max_length=12000)
    priority: str = Field(default="High", max_length=20)
    issue_group: str = Field(default="other", max_length=60)
    attachment_type: str = Field(default="", max_length=10)
    redacted_preview_base64: str | None = Field(default=None, max_length=3_000_000)
    confirm_merge_ticket_id: int | None = Field(default=None, ge=1)
    create_separate: bool = False

    @field_validator("priority")
    @classmethod
    def validate_priority(cls, value):
        allowed = {"Low", "Normal", "High", "Urgent"}
        if value not in allowed:
            raise ValueError("Priority must be Low, Normal, High, or Urgent.")
        return value

    @field_validator("contact_details")
    @classmethod
    def validate_contact_details(cls, value):
        is_email = bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value))
        phone_digits = re.sub(r"\D", "", value)
        if not is_email and not 7 <= len(phone_digits) <= 15:
            raise ValueError("Enter a valid phone number or email address.")
        return value


class TicketResponse(BaseModel):
    ticket_id: int
    duplicate: bool
    message: str


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=2000)
    retrieval_question: str = Field(min_length=1, max_length=4000)
    conversation_history: str = Field(default="", max_length=12000)
    order_id: str | None = Field(default=None, max_length=80)
    response_language: str = Field(default="English", min_length=2, max_length=30)

    @field_validator("response_language")
    @classmethod
    def normalize_response_language(cls, value):
        supported = {"english": "English", "hindi": "Hindi", "spanish": "Spanish", "french": "French"}
        if value.casefold() == "hinglish":
            return "Hindi"
        if value.casefold() not in supported:
            raise ValueError("Choose English, Hindi, Spanish, or French.")
        return supported[value.casefold()]


class ChatResponse(BaseModel):
    reply: str
    sources: list[dict]


def _require_api_key(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
):
    expected = _ensure_api_token()
    supplied = credentials.credentials if credentials else ""
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Valid bearer token required.")


@asynccontextmanager
async def _lifespan(_app):
    initialize_database()
    _ensure_api_token()
    yield


app = FastAPI(
    title="Customer Support API",
    version="1.0.0",
    description=(
        "Local demo API for policy-based chat answers and handoff tickets. "
        "Tickets are stored in this project’s SQLite database."
    ),
    lifespan=_lifespan,
)


@app.get("/health")
def health_check():
    return {"status": "ok", "mode": "local-demo"}


@app.post(
    "/api/v1/chat",
    response_model=ChatResponse,
    dependencies=[Depends(_require_api_key)],
)
def answer_chat(request: ChatRequest):
    """Search the local policy knowledge base and form a grounded answer."""
    started = time.perf_counter()
    try:
        sources = search_policies(request.retrieval_question)
        reply = generate_answer(
            request.question,
            sources,
            request.conversation_history,
            order_id=request.order_id,
            response_language=request.response_language,
        ) if sources else ""
        record_event("chat_completed", latency_ms=round((time.perf_counter() - started) * 1000, 1),
                     source_count=len(sources))
        return ChatResponse(reply=reply, sources=sources)
    except Exception as error:
        record_event("service_failure", component="chat", error_type=type(error).__name__)
        raise



@app.post(
    "/api/v1/tickets",
    response_model=TicketResponse,
    dependencies=[Depends(_require_api_key)],
)
def receive_ticket(request: TicketRequest):
    """Validate, mask and persist a support request in the local demo database."""
    issue = mask_sensitive_data(request.issue)
    evidence = mask_sensitive_data(request.evidence)
    preview_bytes = None

    if request.redacted_preview_base64:
        try:
            preview_bytes = base64.b64decode(
                request.redacted_preview_base64,
                validate=True,
            )
        except (binascii.Error, ValueError) as error:
            raise HTTPException(status_code=422, detail="Preview encoding is invalid.") from error
        if len(preview_bytes) > MAX_PREVIEW_BYTES:
            raise HTTPException(status_code=413, detail="Redacted preview exceeds 2 MB.")
        if not preview_bytes.startswith(bytes.fromhex("89504e470d0a1a0a")):
            raise HTTPException(status_code=422, detail="Only a redacted PNG preview is accepted.")

    duplicate = find_open_duplicate(
        customer_name=request.customer_name,
        order_id=request.order_id,
        issue=issue,
    )
    if duplicate and not request.create_separate:
        ticket_id = duplicate["ticket_id"]
        if request.confirm_merge_ticket_id == ticket_id:
            add_ticket_attachment(ticket_id, evidence, request.attachment_type, preview_bytes)
        return TicketResponse(
            ticket_id=ticket_id,
            duplicate=True,
            message=f"A matching open ticket #{ticket_id} was found.",
        )

    ticket_id = create_ticket(
        customer_name=request.customer_name,
        # Contact details are required for a callback, so keep the exact value
        # the customer explicitly entered. The local-only demo stores this PII.
        contact_details=request.contact_details,
        order_id=request.order_id,
        product=request.product,
        issue=issue,
        evidence=evidence,
        priority=request.priority,
        issue_group=request.issue_group,
        attachment_type=request.attachment_type,
    )
    if evidence or preview_bytes:
        add_ticket_attachment(
            ticket_id,
            evidence,
            request.attachment_type,
            preview_bytes,
        )

    return TicketResponse(
        ticket_id=ticket_id,
        duplicate=False,
        message=f"Demo ticket #{ticket_id} was saved locally.",
    )
