# Northstar Customer Support Assistant

A local training project built with Streamlit, LangChain and FAISS. It helps a customer review policy evidence and request human support. All policies, agents, tickets and service targets are fictional examples. The local API stores requests in SQLite and does not deliver them to a company helpdesk.

## Setup

Use Python with a virtual environment from this folder. On Windows PowerShell run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The embedding model downloads on first use. Image OCR requires the separate Tesseract executable. PDF text extraction can work without OCR. For local answer generation, install Ollama and pull `llama3.2`.

## Run

Open two terminals in this folder. Start the API in the first terminal

```powershell
.\.venv\Scripts\python.exe -m uvicorn support_api:app --host 127.0.0.1 --port 8765
```

Start Streamlit in the second terminal

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open the address printed by Streamlit. Keep both terminals running. The default answer mode returns a supporting policy excerpt. To enable Ollama, set `$env:SUPPORT_ANSWER_MODE="ollama"` in the API terminal before starting it. The app falls back to an excerpt if generation fails. Translation uses Ollama when available and otherwise returns the original text.

## How the flow works

1. `app.py` collects the question and shows the response and sources.
2. `triage_helper.py` identifies language, sentiment and risk using rules.
3. `support_api.py` receives chat requests. `langchain_helper.py` searches the local FAISS index and selects applicable policy versions.
4. The handoff form collects missing details. `priority_helper.py` calculates a score from `priority_rules.json`.
5. `ticket_helper.py` saves the ticket and assigns a demo agent. `sla_helper.py` calculates due times using `support_calendar.json`.

## Configuration and policy updates

Edit `support_calendar.json` for timezone, working days, hours, holidays and SLA targets. Weekdays use Monday as 0. Edit `priority_rules.json` for scoring and `agent_skills.json` for agent skills and availability. Language choices and session limits live in `chat_session_config.json`.

Use `python knowledge_base_manager.py validate` to check the active CSV. The guide in `KNOWLEDGE_BASE_GUIDE.md` describes updates and rollback. Policy rows include their source name and section for citations.

## Evaluation

Review `data/evaluation_cases.csv` with the checklist in `EVALUATION.md`. Record results locally using fictional examples only.

## Limits and local data

This project is a learning MVP. It has no company helpdesk connection, production identity system or live order lookup. The example support number is a placeholder. Rule based language and sentiment detection can be wrong. OCR and translation need local dependencies and may require review. Do not commit the virtual environment, API key, databases, uploaded files or actual customer information. `.gitignore` excludes local runtime files.

## Submission walkthrough

- Ask about returns, then ask about returns as of 2025-06-01 to compare policy versions.
- Ask about a topic outside the sample policies and check the clarification or fallback.
- Request human support, review the prefilled fields and priority, and submit a fictional ticket.
- Open Recent tickets to inspect assignment, creation time, target and due time.
- Review the response and citation with `EVALUATION.md` and `data/evaluation_cases.csv`.

## Explain the implementation

The UI sends a question to the local API. The retriever selects an applicable policy version and returns its text and citation. The default mode displays an excerpt. Optional Ollama generation uses the selected context. The handoff form collects missing details, calculates priority from configurable points and saves the ticket locally. SLA calculations count configured working hours and skip weekends and holidays.

## Installation notes

Use Python 3.11 or newer. On Windows, install the `tzdata` dependency listed in requirements for named timezones. A first run may download the embedding model. Keep the API and Streamlit terminals open while using the app.

## Scheduled operations

Run the local worker in a third terminal alongside the API and chat:

```powershell
.\.venv\Scripts\python.exe pipeline_worker.py --watch
```

The worker checks ticket deadlines each minute, records local operational events,
and processes policy candidates during the configured maintenance window.
Edit `pipeline_config.json` for the timezone, schedule, retry intervals,
maintenance window and quality examples. The default window is 02:00–03:00.
A candidate is checked before activation. During the five-minute observation
period, a failed quality check restores the previous CSV. Retries are scheduled
15, 30 and 60 minutes after failures, subject to the maintenance window.

For document import, place TXT, text-based PDF or DOCX files in
`data/document_inbox/`. Each file needs a matching metadata JSON file, for
example `refund.txt.json`, containing policy_id, title, version, product,
region, access_level, effective_date and expiry_date. The worker reuses
unchanged document content and embedding chunks. Invalid documents receive
a reason file in the quarantine folder. Imported documents form a complete
candidate snapshot, so include every policy that should remain active.

Quality checks use configured keyword retrieval examples and expected facts.
They do not measure general answer accuracy. Review new content and expand the
examples for the intended deployment. Runtime metrics are written under data.

## Ticket operations

Use the operator CLI to move local tickets through their lifecycle.

```powershell
.\.venv\Scripts\python.exe ticket_operations.py list
.\.venv\Scripts\python.exe ticket_operations.py status 1 "In progress" --note "Assigned for review"
.\.venv\Scripts\python.exe ticket_operations.py status 1 Resolved --note "Customer confirmed resolution"
```

The transition history is stored in the local database. The API, Streamlit
and worker should run in separate terminals. For generated answers, start
the API with `SUPPORT_ANSWER_MODE=ollama` and a running Ollama service.
Generated replies receive a basic citation and number consistency check.
This check cannot establish full factual correctness.

## Deployment boundaries

The provided interface and API run locally. A company deployment still needs
company identity and helpdesk services, a hosted database and managed runtime,
operational ownership, and acceptance testing with real approved policy data.
The example contact number and policies are placeholders. The project does not
send requests to a real company team.

## Functional tests

Run `python -m unittest test_workflows -v` from the project environment.
The tests cover sentiment examples, ticket transitions and duplicates, working
hours, priority scoring, evidence extraction and answer consistency checks.

## Local helpdesk workspace

Keep the API and customer chat running. Open a separate terminal in the project folder and start the operator workspace.

```powershell
.\.venv\Scripts\python.exe -m streamlit run helpdesk_app.py --server.port 8502
```

Submit a support request from the customer chat. In Support Workspace, refresh the inbox, select the ticket, review its details and update its status with a note. The activity panel shows status changes. Both interfaces use the same local ticket database.

This is a local demonstration. The workspace has no separate login or company identity integration. Use fictional data and do not expose it publicly. Company authentication and a real helpdesk connection require an approved deployment.
