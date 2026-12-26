# Adaptive task workspace

## What runs

The web workspace is available at `/agent`. The native command palette and saved-workflow run routes create durable tasks through [Service](../core/agent/service.py). Existing themes, workflow editing, settings, and desktop tool implementations remain in use.

Each task stores its objective, constraints/options, declared criteria, current hypothesis, completed criteria, observations, evidence, failures, retry counts, remaining goals, source provenance, artifacts, draft, approvals, and delivery receipts. SQLite checkpoints live in `logs/agent/tasks.db`; generated files are scoped to `logs/agent/artifacts/<task-id>/`.

The engine selects an action whose dependencies and data prerequisites are satisfied. It prefers evidence gathering before independent side effects. Structured tool results are evaluated after each action. Insufficient evidence or failed assumptions invoke Antigravity with bounded structured state; transient read errors receive bounded exponential backoff. Missing delivery configuration pauses with the draft intact. All declared criteria need evidence and generated files are rechecked before completion.

Guided desktop runs also journal a pending visual check at each major transition. Shadow captures a fresh target frame and requires Antigravity to read that frame before accepting a verdict. A read-only follow-up such as checking a visible label can share a frame with the preceding input. A loading state retries the capture. A mismatch goes back to the planner with local evidence. The final verdict must confirm the objective, and the action journal must independently support every goal. Failed or interrupted observation can resume without replaying an input. An ambiguous side effect stops automatic retries.

The palette remembers the foreground app when it opens. To identify a conversation, the model can request a read-only check of the existing WhatsApp conversation even when the initial app context was missing. Only the chat header is used for visual review of a chat. The editor, the exact draft and any new outgoing receipt are checked locally.

Antigravity decides whether the user requested a lookup, draft or immediate WhatsApp send. Explicit sends require a unique chat and verified composer. Business API delivery remains separate.

Recoverable search, focus and chat selection problems go to Antigravity before message entry. The model chooses a bounded recovery action such as refocusing, refreshing search or waiting for the view. The executor preserves the matched recipient and message. After submission only read-only verification is allowed. Shadow checks a new outgoing WhatsApp Desktop row for the exact text and status. Diagnostics stay in the local task store. The island displays progress, essential questions and a concise outcome.

The structured form provides output preferences to the model. Each objective receives a new plan. Saved steps and past experiences are excluded.

## Configuration

Install the existing desktop dependencies from the README, plus:

```powershell
python -m pip install -r requirements-agent.txt
python main.py
```

For the web workspace alone:

```powershell
python -m uvicorn src.architecture.roi_dashboard:app --host 127.0.0.1 --port 8000
```

Use one server process/worker per data directory. Do not run a second dashboard alongside `main.py` on the same port. The application is a local single-user workspace; do not bind it publicly. Exact-action approval and same-origin checks are not user authentication.

With `python-dotenv` installed, the service loads the repository `.env` without replacing existing process environment variables. Copy variable names from [.env.example](../.env.example); keep credentials untracked. No secrets are returned by the task API.

| Variable | Purpose |
| --- | --- |
| `ANTIGRAVITY_CLI` | Optional absolute path to `agy`. Uses signed-in CLI print mode. Model requests can send task data to Google even when web retrieval is off. |
| `ANTIGRAVITY_MODEL` | Optional model from `agy models`. Blank uses the CLI default. |
| `AGENT_STRUCTURED_OUTPUT` | Default `1` requests schema-based output. Application validation still applies with `0`. |
| `AGENT_MAX_STEPS` / `AGENT_MAX_REPLANS` / `AGENT_MAX_RETRIES` | Defaults: 30 actions, 4 model plans, 2 additional transient-read attempts |
| `AGENT_TASK_TIMEOUT` | Default 300 active seconds; time waiting for approval is excluded |
| `AGENT_IMPORT_DIR` | Optional authorized document directory; default `logs/agent/incoming` |
| `AGENT_PDF_FONT` | Unicode TTF path; Windows defaults to Arial; unsupported characters fail with an actionable message |
| `BRAVE_SEARCH_API_KEY` | Public web search; individual tasks must enable internet access |
| `AGENT_EMAIL_PROVIDER` | `smtp` (default) or `outlook` |
| `AGENT_SMTP_HOST`, `AGENT_SMTP_PORT`, `AGENT_EMAIL_FROM` | SMTP server, port (587 default; 465 for implicit TLS), sender |
| `AGENT_SMTP_USER`, `AGENT_SMTP_PASSWORD` | Optional authenticated SMTP credentials |
| `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_API_VERSION` | Authorized Meta Business Cloud API configuration; use a version supported by your app |
| `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET` | Optional webhook verification and signature validation |

Use Settings to test Antigravity after signing in with agy login. Invalid or unavailable model output can trigger replanning or pause the task.

## Representative workflows

- **Offline summary to PDF:** paste source notes, choose concise mode and PDF, then Create task. Inspect attributed excerpts and download the verified file. No model or network is needed.
- **Research to report:** enable internet access, configure Brave search, and describe the subject and missing context. The planner can refine queries and inspect public links. Search snippets are candidates, not evidence.
- **Document to briefing:** place a supported document in the import directory and list its filename. Choose briefing and an output format. The model may synthesize source-linked entries; if synthesis fails citation validation, applicable modes fall back to explicitly labeled extraction. Audience rewrites/translations pause if they cannot be validated.
- **Report to email:** select email, supply the full recipient, and choose a file format. The exact body, subject, recipient, and attachment hashes are shown before approval. A configured provider is required to submit.
- **Report to WhatsApp:** select WhatsApp Business and an E.164 recipient (for example, `+<country code><number>`). Confirm consent and an active customer-service window. The adapter supports text or one document. A document caption is shortened before approval, so the reviewed draft matches the submitted content.

No recipient directory, approved-template sender, authenticated browser research, or OCR engine is provided by this runtime. The application asks for missing details rather than guessing contacts or inventing facts. Downloads remain available when delivery cannot proceed.

## Evidence and content limits

Research supports public HTTPS on port 443, with validated public DNS addresses pinned to the TLS connection. Redirects are revalidated, robots restrictions and bounded crawl delays are respected, and authentication failures stop retrieval. Transfers are capped at 2 MB; extracted source text is bounded. Local documents are limited to 10 MB and compressed Office document expansion is bounded. Supported import types are TXT, Markdown, JSON, CSV, PDF, DOCX, and XLSX.

Source titles, URLs, timestamps, and exact excerpts are retained. Multiple distinct hosts are a coverage condition, not a proof of independence or factual truth. The model can report conflicts and uncertainty, but the runtime does not independently fact-check every claim. Source ID/excerpt validation proves provenance, not semantic entailment. Generated synthesis carries this limitation; factual fallbacks and fabricated citations are disabled.

Content modes use source-attributed extraction or model transformations. Source-backed definitions and examples can be included; absent facts are not filled in. Structured extraction uses `finding`, `source`, and `evidence` columns. Plain text and office/PDF exports retain source references as readable text; they are not a complete Markdown layout renderer. Complex scientific layouts, OCR-only documents, arbitrary extraction schemas, and every writing system's shaping behavior are outside the verified scope.

Generated artifacts use atomic replacement, reopen validation, and SHA-256 checks. CSV/XLSX cells guard against spreadsheet formula execution. Changed or missing attachments invalidate delivery and downloads. PDF characters missing from the configured font cause a clear failure rather than silent omission.

## Autonomous execution, recovery, and delivery semantics

The agent proceeds autonomously through its adaptive task workflow without requiring user confirmation, approval dialogs, or review gates at every step. Routine internal operations (desktop automation, research, summarization, document compilation, export, and validation) execute continuously.

Provider communications (Email, WhatsApp Business) requested with an explicit recipient and channel proceed automatically via configured providers. Unsolicited or unconfigured deliveries without user authorization require explicit review. Missing credentials or provider unavailability (e.g., unconfigured SMTP host or WhatsApp access token) pause execution safely with state `needs_input` as genuine configuration blockers, preserving drafts and artifacts.

An atomic action journal is written before invocation. A crash, timeout, or ambiguous submission leaves an uncertain outcome that is never automatically repeated. Retries of transient reads are bounded; recoverable execution errors trigger adaptive replanning without requiring user intervention.

Status meanings:

- `running` / `queued`: actively executing through the planned subgoals autonomously.
- `awaiting_approval`: prepared delivery requires explicit review because recipient authorization was not provided.
- `needs_input`: genuine blocker encountered (e.g. missing provider credentials or unavailable capability) requiring user clarification.
- `paused` / `cancelled`: stops at an action checkpoint. An in-flight request or desktop operation cannot be recalled.
- `uncertain`: an action outcome is ambiguous; automatic repetition is disabled to prevent duplicate side effects.
- Email `accepted`: SMTP accepted submission, not recipient delivery.
- Email `submitted_to_outlook`: Outlook accepted the Send call; inspect its Outbox/Sent Items for subsequent status.
- WhatsApp `accepted`: a message ID was returned. Signed webhook statuses can subsequently report `sent`, `delivered`, `read`, or `failed`.
- Task `completed`: all declared criteria have tool evidence and artifacts are verified.

Desktop handlers log evidence upon successful execution and verify each action automatically, enabling the agent to evaluate the outcome and proceed immediately to subsequent steps without manual confirmation gates. Desktop execution is serialized within the application process.

The optional webhook uses `/api/agent/whatsapp/webhook` for GET verification and HMAC-SHA256 validated POST receipts. To use it, configure a trusted gateway that forwards only this endpoint to loopback with the local Host header; never expose the entire unauthenticated workspace. Deployment of such a gateway is not included. Receipt processing currently matches the most recent 100 task records and only updates terminal task delivery records.

## Persistent experience

Local history provides a record of outcomes. The planner only receives the current task and its observations.

## Verification

Desktop action names are enumerated in the capability contract and validated before approval. Invalid model plans and invalid actions in saved checkpoints enter bounded replanning; they cannot become executable merely through approval. Model connection failures are retained in task failure history with a configuration recovery message.

Routine completion and errors appear in the command island. Critical choices and missing facts use a translucent prompt. Password entry happens directly in the destination application.

Automated coverage lives in [runtime tests](../tests/test_agent_runtime.py), [API tests](../tests/test_agent_api.py), and the existing UI, workflow, and command-routing suites. Provider tests are mocked and never send actual messages. Tests cover dynamic replanning, refinement, bounded retries, pause/cancel, checkpoint recovery, approval changes, ambiguity, artifact reopening/hashes, formula protection, source boundaries, receipts, expiry, and feedback.

```powershell
python -m unittest discover -s tests -p "test_agent*.py" -v
python -m unittest discover -s tests -p test_ui_contracts.py -v
```

Before the Antigravity migration, the browser completed an offline source-to-PDF task and prepared/cancelled an email draft. Public research was exercised against Python's official documentation. The installed Qwen3VL model was started through llama-server with an 8192-token context. A real model-planned summary-to-Markdown task completed after two invalid plans were rejected and repaired; a source-linked audience-mode response also passed reference/excerpt validation. This does not establish reliability on arbitrary objectives or semantic correctness of every rewrite. SMTP, Outlook, Brave credentialed search, and Meta live delivery were not exercised. Provider acceptance/receipt behavior is covered with test doubles and synthetic signed payloads. No real message was sent.

References: [Brave Web Search API](https://api-dashboard.search.brave.com/app/documentation/web-search/get-started), [Meta WhatsApp Business messaging](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages), [llama.cpp structured-output server API](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md). DevRelay community research was attempted but required account sign-in; no community findings are claimed.
