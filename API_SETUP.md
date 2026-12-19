# Local support ticket API

This is a learning/demo REST API. It accepts a handoff from the Streamlit app and
saves it to the project's local SQLite ticket database. It does **not** send
anything to a company support team.

## Install the API packages

Run these commands from the project folder in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Start both services

Open two VS Code terminals, both in this project folder.

Terminal 1 — local API:

```powershell
.\.venv\Scripts\python.exe -m uvicorn support_api:app --host 127.0.0.1 --port 8765
```

Terminal 2 — customer chat:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

The API creates `data/support_api.key` on first start. The app uses this key to
authenticate normal policy-chat requests and handoff tickets. Keep the API bound
to `127.0.0.1`; do not expose this demo service to the internet or a company network.

Customer name/contact details are stored in the local demo ticket database so a
support agent could follow up in a future real integration. Use fictional data
while learning and testing.

## API routes

- `GET /health` — local service status.
- `POST /api/v1/chat` — search local sample policies and return a grounded answer.
- `POST /api/v1/tickets` — validated, authenticated ticket creation.

The API validates chat and ticket fields. Ticket submissions mask common
sensitive values, check for an existing open duplicate, and store only the
redacted PNG preview/OCR evidence supplied by the app. Normal chat policy lookup
and answer generation now run through this local API. A company integration
later needs its official endpoint, credentials, field mapping, and approval from
that company.
