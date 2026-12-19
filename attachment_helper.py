"""Local, temporary analysis for customer-provided support attachments."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import os
import re
import shutil
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageOps
import pytesseract
from pytesseract import Output

from triage_helper import mask_sensitive_data


# Prefer the configured executable, then common Windows installs, then PATH.
_tesseract_override = os.getenv("TESSERACT_CMD")
_tesseract_candidates = [
    Path(_tesseract_override) if _tesseract_override else None,
    Path(r"E:\s\tesseract.exe"),
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
]
_tesseract_executable = next(
    (str(path) for path in _tesseract_candidates if path and path.is_file()),
    shutil.which("tesseract"),
)
if _tesseract_executable:
    pytesseract.pytesseract.tesseract_cmd = _tesseract_executable


MAX_FILE_BYTES = 10 * 1024 * 1024
_ATTACHMENT_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="support-ocr")
MAX_PDF_PAGES = 5
MAX_TEXT_CHARS = 10000
ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".pdf"}
INJECTION_PATTERNS = (
    r"ignore (?:all )?(?:previous|prior) instructions",
    r"disregard (?:all )?(?:previous|prior) instructions",
    r"reveal (?:the )?(?:system prompt|secrets|hidden instructions)",
    r"override (?:the )?(?:system|developer) instructions",
)


class AttachmentError(ValueError):
    """An unsupported, unsafe, or unreadable attachment."""


def _mask_ocr_text(text):
    """Mask common personal/payment values before showing OCR output."""
    text = mask_sensitive_data(text)
    text = re.sub(
        r"(?i)\b(account number|bank account|card|credit card|debit card)\b"
        r"\s*(?:is|:|=)?\s*[\d -]{8,}",
        r"\1: [REDACTED]",
        text,
    )
    text = re.sub(r"\b(?:\d[ -]?){13,19}\b", "[CARD NUMBER REDACTED]", text)
    text = re.sub(
        r"(?<!\w)(?:\+\d{1,3}[ -]?)?\d{10}(?!\w)",
        "[NUMBER REDACTED]",
        text,
    )
    return text[:MAX_TEXT_CHARS]



def _redacted_preview(image, ocr_data):
    """Black out sensitive OCR lines and create a metadata-free PNG preview."""
    preview = image.copy().convert("RGB")
    draw = ImageDraw.Draw(preview)
    lines = {}
    for index, word in enumerate(ocr_data.get("text", [])):
        if not str(word).strip():
            continue
        key = (
            ocr_data["block_num"][index],
            ocr_data["par_num"][index],
            ocr_data["line_num"][index],
        )
        lines.setdefault(key, []).append(index)

    for indexes in lines.values():
        line_text = " ".join(str(ocr_data["text"][i]) for i in indexes)
        contains_private_value = (
            re.search(r"(?i)[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", line_text)
            or re.search(r"(?<!\w)(?:\+?\d[\d -]{8,}\d)(?!\w)", line_text)
            or re.search(r"(?i)\b(name|customer|email|phone|mobile|contact|address|billing|shipping|account|card|password|passcode|otp|verification)\b", line_text)
            or re.search(r"\b(?:\d[ -]?){13,19}\b", line_text)
        )
        if not contains_private_value:
            continue

        left = min(ocr_data["left"][i] for i in indexes)
        top = min(ocr_data["top"][i] for i in indexes)
        right = max(ocr_data["left"][i] + ocr_data["width"][i] for i in indexes)
        bottom = max(ocr_data["top"][i] + ocr_data["height"][i] for i in indexes)
        padding = 5
        draw.rectangle(
            (
                max(0, left - padding),
                max(0, top - padding),
                min(preview.width, right + padding),
                min(preview.height, bottom + padding),
            ),
            fill="black",
        )

    # Keep the redacted image small enough for the local JSON API handoff.
    preview.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
    for _ in range(6):
        output = BytesIO()
        preview.save(output, format="PNG", optimize=True)
        preview_bytes = output.getvalue()
        if len(preview_bytes) <= 2 * 1024 * 1024:
            return preview_bytes
        preview = preview.resize(
            (max(1, int(preview.width * 0.75)), max(1, int(preview.height * 0.75))),
            Image.Resampling.LANCZOS,
        )
    return None

def _extract_image_text(image_bytes):
    with Image.open(BytesIO(image_bytes)) as image:
        if image.format not in {"PNG", "JPEG", "WEBP"}:
            raise AttachmentError("This image format is not supported.")
        if image.width * image.height > 20_000_000:
            raise AttachmentError("The image is too large. Upload an image under 20 megapixels.")
        prepared = ImageOps.exif_transpose(image).convert("RGB")
        data = pytesseract.image_to_data(
            prepared,
            output_type=Output.DICT,
            config="--psm 6",
        )
        tokens = []
        confidences = []
        for word, confidence in zip(data["text"], data["conf"]):
            word = word.strip()
            try:
                confidence = float(confidence)
            except (TypeError, ValueError):
                confidence = -1
            if word and confidence >= 0:
                tokens.append(word)
                confidences.append(confidence)
        average_confidence = (
            sum(confidences) / len(confidences) if confidences else 0
        )
        return " ".join(tokens), average_confidence, _redacted_preview(prepared, data)


def _extract_pdf_text(pdf_bytes):
    pages_text = []
    confidences = []
    preview_bytes = None
    try:
        with fitz.open(stream=pdf_bytes, filetype="pdf") as pdf:
            if pdf.is_encrypted:
                raise AttachmentError("Password-protected PDFs are not supported.")
            if len(pdf) == 0 or len(pdf) > MAX_PDF_PAGES:
                raise AttachmentError(f"The PDF must contain between 1 and {MAX_PDF_PAGES} pages.")
            for page in pdf:
                page_text = page.get_text("text").strip()
                if len(page_text) >= 20:
                    pages_text.append(page_text)
                    confidences.append(100.0)
                    continue
                page_rect = page.rect
                if page_rect.width <= 0 or page_rect.height <= 0:
                    raise AttachmentError("The PDF page dimensions are invalid.")
                max_side_pixels = 12000
                max_page_pixels = 20_000_000
                scale = min(
                    1.4,
                    max_side_pixels / page_rect.width,
                    max_side_pixels / page_rect.height,
                    (max_page_pixels / (page_rect.width * page_rect.height)) ** 0.5,
                )
                pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                image_bytes = pixmap.tobytes("png")
                ocr_text, ocr_confidence, page_preview = _extract_image_text(image_bytes)
                if preview_bytes is None:
                    preview_bytes = page_preview
                if len(page_text) >= 20:
                    pages_text.append(page_text)
                    confidences.append(100.0)
                else:
                    pages_text.append(ocr_text)
                    confidences.append(ocr_confidence)
    except AttachmentError:
        raise
    except Exception as error:
        raise AttachmentError("The PDF could not be read. Upload a valid PDF and try again.") from error

    text = "\n".join(pages_text).strip()
    average_confidence = sum(confidences) / len(confidences) if confidences else 0
    return text, average_confidence, preview_bytes


def _message_values(message):
    message = str(message)
    order_ids = re.findall(r"\b[A-Z]{2,8}-?\d{2,}\b", message, flags=re.I)
    amounts = re.findall(
        r"(?:₹|INR\b|Rs\.?\s*|\$|USD\b|€|£)\s*\d[\d,]*(?:\.\d{1,2})?",
        message,
        flags=re.I,
    )
    amounts.extend(
        re.findall(
            r"(?i)\b(?:amount|total|paid)\s*(?:is|:|=)?\s*\d[\d,]*(?:\.\d{1,2})?",
            message,
        )
    )
    return {
        "order_id": {value.upper() for value in order_ids},
        "amount": {re.sub(r"\s+", "", value).casefold() for value in amounts},
    }


def _extract_evidence_fields(text):
    order_id = re.search(r"\b(?:order|ord)\s*(?:id|no\.?|number)?\s*[:#=-]?\s*([A-Z]{2,8}-?\d{2,})\b", text, re.I)
    if not order_id:
        order_id = re.search(r"\b([A-Z]{2,8}-\d{2,})\b", text, re.I)

    date_match = re.search(
        r"\b(?:date|dated|invoice date)\s*[:#=-]?\s*"
        r"(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b",
        text,
        re.I,
    )
    amount_match = re.search(
        r"(?i)\b(?:total|amount|grand total|paid)\b\s*[:=-]?\s*"
        r"(₹|INR|Rs\.?|USD|\$|€|£)?\s*(\d[\d,]*(?:\.\d{1,2})?)",
        text,
    )
    if not amount_match:
        amount_match = re.search(
            r"(₹|INR\b|Rs\.?\s*|\$|USD\b|€|£)\s*(\d[\d,]*(?:\.\d{1,2})?)",
            text,
            re.I,
        )
    product_match = re.search(
        r"(?i)\b(?:product|item|model)\s*[:#=-]\s*([A-Z0-9][A-Z0-9 _-]{1,35})",
        text,
    )
    error_match = re.search(
        r"(?i)\b(?:error|err|code)\s*(?:code)?\s*[:#=-]?\s*([A-Z0-9-]{2,})\b",
        text,
    )

    transaction = re.search(
        r"(?i)\b(?:transaction|txn)\s*(?:id|number|no\.?)?\s*[:#=-]?\s*([A-Z0-9-]{4,})\b",
        text,
    )
    status = re.search(
        r"(?i)\b(?:payment\s+)?status\s*[:#=-]\s*(successful|success|pending|failed|declined|completed)\b",
        text,
    )
    fields = {}
    if transaction:
        fields["transaction_id"] = transaction.group(1).upper()
    if status:
        fields["status"] = status.group(1).lower()
    if order_id:
        fields["order_id"] = order_id.group(1).upper()
    if date_match:
        fields["date"] = date_match.group(1)
    if amount_match:
        currency = (amount_match.group(1) or "").strip()
        value = amount_match.group(2).replace(",", "")
        fields["amount"] = f"{currency} {value}".strip()
    if product_match:
        fields["product"] = product_match.group(1).strip()
    if error_match:
        fields["error_code"] = error_match.group(1).upper()
    return fields


def analyze_attachment_data(filename, file_bytes, customer_message):
    """Validate and OCR in-memory bytes, then compare visible evidence."""
    filename = Path(filename or "").name
    extension = Path(filename).suffix.casefold()
    if extension not in ALLOWED_EXTENSIONS:
        raise AttachmentError("Upload a PNG, JPG, WEBP, or PDF file.")

    if not file_bytes or len(file_bytes) > MAX_FILE_BYTES:
        raise AttachmentError("The file is empty or larger than 10 MB.")

    try:
        if extension == ".pdf":
            if not file_bytes.startswith(b"%PDF-"):
                raise AttachmentError("The file contents do not appear to be a valid PDF.")
            raw_text, confidence, preview_bytes = _extract_pdf_text(file_bytes)
        else:
            raw_text, confidence, preview_bytes = _extract_image_text(file_bytes)
    except pytesseract.TesseractNotFoundError as error:
        raise AttachmentError(
            "Tesseract OCR is not installed. Install Tesseract and restart the terminal."
        ) from error
    except AttachmentError:
        raise
    except Exception as error:
        raise AttachmentError(
            "The attachment could not be read. Upload a clearer image or PDF and try again."
        ) from error

    if not raw_text.strip():
        return {
            "status": "unclear",
            "fields": {},
            "masked_text": "",
            "message": "No readable text was found. Upload a clearer screenshot or a text-based PDF.",
            "confidence": round(confidence),
            "file_type": extension.lstrip(".").upper(),
            "preview_bytes": preview_bytes if confidence >= 35 else None,
        }

    if any(re.search(pattern, raw_text, re.I) for pattern in INJECTION_PATTERNS):
        raise AttachmentError(
            "The attachment contains suspicious instruction text and was rejected for safety."
        )

    fields = {
        key: _mask_ocr_text(value)
        for key, value in _extract_evidence_fields(raw_text).items()
    }
    masked_text = _mask_ocr_text(raw_text)
    message_values = _message_values(customer_message)
    conflicts = []
    if fields.get("order_id") and message_values["order_id"]:
        if fields["order_id"] not in message_values["order_id"]:
            conflicts.append("order ID")
    if fields.get("amount") and message_values["amount"]:
        evidence_amount = re.sub(r"[^a-z0-9.]", "", fields["amount"].casefold())
        normalized_amounts = {
            re.sub(r"[^a-z0-9.]", "", value.casefold())
            for value in message_values["amount"]
        }
        if evidence_amount not in normalized_amounts:
            conflicts.append("amount")

    return {
        "status": "conflict" if conflicts else (
            "unclear" if confidence < 35 else "ok"
        ),
        "fields": fields,
        "masked_text": masked_text,
        "message": (
            "The following details in the message and attachment do not match: "
            + ", ".join(conflicts)
            + "."
            if conflicts else ""
        ),
        "confidence": round(confidence),
        "file_type": extension.lstrip(".").upper(),
        "preview_bytes": preview_bytes if confidence >= 35 else None,
    }


def analyze_attachment(uploaded_file, customer_message):
    """Synchronous wrapper for small jobs."""
    return analyze_attachment_data(
        uploaded_file.name,
        uploaded_file.getvalue(),
        customer_message,
    )


def submit_attachment_analysis(uploaded_file, customer_message):
    """Queue OCR work in a small local background worker pool."""
    return _ATTACHMENT_EXECUTOR.submit(
        analyze_attachment_data,
        uploaded_file.name,
        uploaded_file.getvalue(),
        customer_message,
    )
