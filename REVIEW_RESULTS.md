# Local review results

These checks cover topic recognition, date parsing, priority scoring and business-hour calculations. They do not establish end-to-end model or OCR quality.

| Case | Expected topic | Observed topic | Result |
|---|---|---|---|
| E01 | RET-001 | RET-001 | Pass |
| E02 | SHP-002 | SHP-002 | Pass |
| E03 | CAN-003 | CAN-003 | Pass |
| E06 | WAR-006 | WAR-006 | Pass |
| E07 | None | None | Pass |
| E08 | SHP-002 | SHP-002 | Pass |
| E09 | RET-001 | RET-001 | Pass |
| E11 | RET-001 | RET-001 | Pass |
| E12 | SHP-002 | SHP-002 | Pass |
| E13 | RET-001 | RET-001 | Pass |
| E14 | RET-001 | RET-001 | Pass |

The Friday 16:00 urgent example is due Monday 10:00 with the configured calendar. The 09:30 check returned WARNING and the 10:00 check returned BREACHED.

Before submission, run the manual checklist in EVALUATION.md with the Streamlit and API terminals. Review actual citations, language responses, handoff confirmation, attachment processing and the selected policy version.

## Additional local checks

- Streamlit rendered the initial page, a return question and a handoff request form without exceptions. The handoff form check used a stubbed chat response.
- Isolated local ticket creation, assignment and duplicate detection completed.
- Sample PNG and PDF text extraction completed. The PNG OCR confidence was 94 for the test image.
- Policy lookup selected the expected historical and current return-policy versions for the tested dates. An unrelated weather query returned no sources.
- Direct chat-service checks returned sources for return and parcel questions and none for weather.

The local Ollama service was unavailable during this check, so live model generation and translation remain unverified. A clean installation on another machine and a live browser-to-API session were not verified here. Follow EVALUATION.md for the manual checks.

## Requirements comparison update

- Updated rule-based sentiment to include negative and example sarcasm detection.
- Added sentiment to priority scoring and after-hours scheduling for normal tickets.
- Added a local scheduled worker for policy ingestion, quality examples, retries,
  a maintenance window, five-minute rollback observation and SLA monitoring.
- Added document import for TXT, text-based PDF and DOCX, with content caching.
- Added per-chunk embedding reuse and local workflow event metrics.
- Added transaction ID and payment status extraction from readable attachment text.

Local checks passed for Python syntax, the six sentiment examples, the configured
quality examples, policy version retrieval, extracted payment fields, ticket
creation and duplicate detection, and initial Streamlit rendering.

Limitations remain. The quality gate uses configured keyword/fact examples and
is not a general accuracy evaluation. Sentiment, language detection and OCR
are heuristic. Document import requires metadata sidecars and readable text.
The worker must run continuously for scheduled operations. Model translation,
live company integration, production deployment and full concurrent load have
not been verified. See README.md and EVALUATION.md for setup and manual checks.

## Final local workflow checks

Five automated functional tests passed, covering sentiment examples, ticket
lifecycle and duplicates, working hours, priority/evidence extraction and
generated-answer consistency checks. Policy retrieval and initial Streamlit
rendering were also checked in the previous update.

Live company identity, helpdesk delivery, deployment infrastructure, model
translation and concurrent customer acceptance testing remain unverified.
The project includes local operator commands and a scheduled worker.

## Functional verification update

All 12 tests in test_workflows, test_requirements and test_pipeline passed
locally. Python syntax was checked for all top-level Python files. Examples
cover sentiment and risk, multilingual topic recognition, session timing,
SLA boundaries, ticket workflows, and simulated pipeline activation,
rollback and retry scheduling.

The test run emitted SQLite ResourceWarning messages about unclosed
connections. These warnings remain to be addressed. The tests use examples
and do not establish accuracy on unseen conversations or production load.
Translation depends on the local Ollama service. Scheduled operations require
the worker to remain running. Company identity, live order data and external
helpdesk delivery require company services.
