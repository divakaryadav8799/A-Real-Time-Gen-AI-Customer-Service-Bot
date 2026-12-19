"""HTTP client used by Streamlit for chat answers and handoff tickets."""

import json
from pathlib import Path
import urllib.error
import urllib.request


PROJECT_FOLDER = Path(__file__).resolve().parent
TOKEN_FILE = PROJECT_FOLDER / "data" / "support_api.key"
DEFAULT_API_URL = "http://127.0.0.1:8765"
REQUEST_TIMEOUT_SECONDS = 120


class SupportAPIError(RuntimeError):
    """A safe, user-displayable local API error."""


def _post_json(route, payload):
    """Send one authenticated JSON request to the local REST service."""
    try:
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError as error:
        raise SupportAPIError(
            "The API key was not found. Start the local support API server first."
        ) from error
    if not token:
        raise SupportAPIError(
            "The API key is empty. Restart the local support API server."
        )

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"{DEFAULT_API_URL}{route}",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(
            request,
            timeout=REQUEST_TIMEOUT_SECONDS,
        ) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code in {401, 403}:
            detail = "API authentication failed. Restart the API server and try again."
        elif error.code == 422:
            detail = "The request did not pass API validation. Check the details and try again."
        elif error.code == 413:
            detail = "The request or attachment exceeds the local API size limit."
        else:
            detail = f"The local API rejected the request (HTTP {error.code})."
        raise SupportAPIError(detail) from error
    except TimeoutError as error:
        raise SupportAPIError(
            "The support service is still loading or processing this request. "
            "Keep its terminal open and try again shortly."
        ) from error
    except urllib.error.URLError as error:
        if isinstance(getattr(error, "reason", None), TimeoutError):
            detail = (
                "The support service is still loading or processing this request. "
                "Keep its terminal open and try again shortly."
            )
        else:
            detail = (
                "Could not connect to the local support API. "
                "Check that its terminal is running."
            )
        raise SupportAPIError(detail) from error
    except json.JSONDecodeError as error:
        raise SupportAPIError(
            "The local support API returned an invalid response."
        ) from error

    return result


def submit_support_ticket(payload):
    """Send a JSON handoff request to the local REST service."""
    result = _post_json("/api/v1/tickets", payload)
    if not isinstance(result, dict) or not isinstance(result.get("ticket_id"), int):
        raise SupportAPIError("The local API returned an invalid response format.")
    return result


def ask_support_chat(payload):
    """Ask the local REST service to retrieve policy sources and answer a chat turn."""
    result = _post_json("/api/v1/chat", payload)
    if (
        not isinstance(result, dict)
        or not isinstance(result.get("reply"), str)
        or not isinstance(result.get("sources"), list)
    ):
        raise SupportAPIError("The local API returned an invalid chat response format.")
    return result
