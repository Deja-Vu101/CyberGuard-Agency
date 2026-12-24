# CyberGuard Support Agency

Rostyslav Kozachkov · Riga Nordic University · Programming for Data Science

CyberGuard is a customer support simulation for reports of online scams. It reads ten fictional tickets, checks them for personal information, assesses urgency and drafts replies using approved guidance. A reviewer checks each draft before it is saved locally. The system never sends replies to customers.

**Example from a local run.** In ticket `CG-000004`, an online shop asked for gift cards in exchange for a discounted laptop. The Triage Specialist marked the ticket as high priority. The Knowledge Researcher selected the shopping article. The reviewer approved a draft advising the customer to pause the purchase, verify the seller independently and avoid paying with gift cards.

## How a daily run works

1. At 19:00, Windows Task Scheduler launches [run_daily.bat](run_daily.bat) on the configured PC. Python calls Qwen3:8B locally through Ollama.
2. Six employees work on each ticket in sequence. The Performance Analyst summarizes the batch, then the Project Manager checks all seven employees’ work.
3. Python saves the results and syncs verified activity to Google Sheets. A complete run produces **62 operations** (10 tickets × 6 tasks, plus 1 analysis and 1 manager review).
4. Google Apps Script sends a separate daily email with the day's figures and a dashboard link. Adding rows to the sheet does not trigger an email.

The same ten tickets are replayed each day. The dashboard counts operations across all synced runs, including repeated examples. The email counts only rows dated today in Riga.

## Team and configuration

I adapted eight employee templates from [ai-employees](https://github.com/markfulton/ai-employees) for customer support. Each employee ID links to its installed manifest. Each role links to the instructions used in the model prompt. Python coordinates the work in [workflow.py](workflow.py).

Read [agency.json](agency.json) first. Paths are relative to the project root. The application checks each installed manifest ID and custom role heading. Python functions implement the responsibilities below. The original employee routines stay inactive.

Use simulated tickets only. Inference stays local. The daily launcher requests Sheets sync automatically. Manual local runs stay offline unless sync is requested. Employees have no tools for sending messages or executing ticket instructions.

| Role | Employee manifest | Task |
| --- | --- | --- |
| [Intake Coordinator](roles/customer-satisfaction-employee.md) | [`customer-satisfaction-employee`](customer-satisfaction-employee/.installed.json) | Assign a ticket ID. |
| [Privacy Reviewer](roles/web-dev-employee.md) | [`web-dev-employee`](web-dev-employee/.installed.json) | Remove selected personal details. |
| [Triage Specialist](roles/gtm-engineer.md) | [`gtm-engineer`](gtm-engineer/.installed.json) | Classify the topic, category and urgency. |
| [Knowledge Researcher](roles/seo-employee.md) | [`seo-employee`](seo-employee/.installed.json) | Find relevant approved guidance. |
| [Response Writer](roles/social-media-employee.md) | [`social-media-employee`](social-media-employee/.installed.json) | Draft a reply. |
| [Quality Reviewer](roles/ad-manager-employee.md) | [`ad-manager-employee`](ad-manager-employee/.installed.json) | Check the draft against the guidance and privacy rules. |
| [Performance Analyst](roles/sales-employee.md) | [`sales-employee`](sales-employee/.installed.json) | Interpret statistics and flag open cases. |
| [Project Manager](roles/chief-of-staff.md) | [`chief-of-staff`](chief-of-staff/.installed.json) | Check seven roles and summarize the batch. |

## Run locally

Open PowerShell in the project root. For a fresh installation on Windows, create the Python 3.12 environment and install dependencies once. See [RESTORE.md](RESTORE.md) for recovery instructions.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Run the tests and a local simulation. The last command requires Ollama and processes just one ticket. Each successful run replaces the previous local results, so save any batch you still need first.

```powershell
.\.venv\Scripts\Activate.ps1
python -m unittest -v
python main.py --mode rule-based-test
python main.py --mode ollama --limit 1
```

**Rule-based test mode** is the default. It uses keyword matches and templates without AI inference. Automated tests mock Ollama. A positive `--limit N` selects the first N tickets in either mode. Omitting it processes the full file.

**Ollama mode** requires a running local Ollama server with `qwen3:8b` already installed. The client in `ollama_client.py` uses only `http://127.0.0.1:11434/api/generate` with proxies and redirects disabled. Streaming and thinking are off, temperature is 0.1 and the socket timeout is 180 seconds per request.

Requests run sequentially, six per ticket followed by two batch requests. Each system prompt includes the configured role file. Ticket data and previous outputs are separate untrusted JSON inputs. Python validates response fields, allowed choices and selected privacy patterns. These checks cannot guarantee correct advice or perfect redaction. Review drafts manually.

Python computes statistics. The analyst interprets them and the manager receives the sanitized results, analysis and completion checks for the daily brief. Failed model calls are logged without substituting rule-based output. Dependent ticket stages are skipped and batch roles can report failures.

## Inputs and outputs

A full run reads ten fictional examples from `data/tickets.json` and guidance from `knowledge-base/approved/guidance.json`. IDs restart at CG-000001 per batch. Only use fictional examples. The simulation flag is a label, and redaction covers selected email, phone, ID and secret patterns only.

Only Intake and Privacy Review handle raw ticket text. Later roles use the sanitized copy and the ticket ID. Unknown topics receive a clarification request. If one stage fails, the workflow skips dependent steps.

Each successful run replaces four files in `output/`.

- `activity_log.csv` records UTC timestamps, employee IDs, tasks and outcomes. The task column includes mode, model when applicable and elapsed seconds.
- `processed_tickets.json` contains sanitized tickets, decisions, drafts and stage statuses.
- `statistics.json` contains counts, unresolved IDs, owners and completion checks.
- `daily_report.txt` summarizes the current batch for the UTC date.

The program exits with a nonzero status if employee checks fail. Tests use temporary output folders. Approval leaves a case open until a simulated resolution is recorded in a future phase.

## Google Sheets export

The project environment uses `google-auth`, `requests` and `gspread`. Use the same Application Default Credentials with service account impersonation as `test_google_sheets.py`. Enable the Sheets API and give the impersonated account editor access. The exporter requests `https://www.googleapis.com/auth/spreadsheets`. Keep credentials outside the repository.

Set the URL in the PowerShell session using the placeholder in [.env.example](.env.example). Python reads the process environment directly. It does not load a .env file automatically.

```
$env:GOOGLE_SHEET_URL = "https://docs.google.com/spreadsheets/d/YOUR_SPREADSHEET_ID/edit"
python google_sheets.py --dry-run
```

The dry run validates and counts unique local CSV rows offline. It cannot determine which records already exist remotely. The **Activity Log** tab must have exactly this first row in A1 through D1.

```
Timestamp,Agent Name,Task Performed,Output Status
```

Both commands below **write to Google Sheets**. Choose the first to sync the last verified successful CSV without running Ollama. The second runs a new batch and syncs only if all required stages and the Project Manager succeed.

```
python google_sheets.py --sync
python main.py --mode ollama --limit 10 --sync-sheets
```

Sync checks worksheet headers and compares all four cell values exactly. It appends unseen rows in a single RAW batch and leaves existing rows intact. New timestamps count as new events. Run one sync at a time because comparison and append are separate requests. If sync fails, the command exits nonzero. Retry the standalone sync before another workflow overwrites the CSV.

## Failure protection and recovery

Every Ollama batch first generates a short structured readiness response with the configured model and a 32-token output limit. The scheduled launcher also checks the model list. The probe contains no tickets and creates no activity row. A successful probe cannot guarantee enough GPU memory for larger prompts.

Connection errors, timeouts and HTTP 408, 429, 500, 502, 503 or 504 get one retry of the affected local request after two seconds. Recognized memory exhaustion stops immediately, including CUDA errors reported through HTTP 500. Unavailable inference stops the remaining stages. No automatic retry replays the batch or repeats a Sheets write.

Failed processing attempts write diagnostics under `output/failed/<UTC timestamp>_<unique suffix>/`. Consult the failed report and activity CSV there. Launcher checks before workflow startup are recorded in `logs/`. The four top-level output files remain from the previous run. A successful workflow stages all four files before replacement and rolls back ordinary replacement errors.

Both automatic and standalone sync require completed activity rows, successful manager checks, zero issues and a matching SHA-256 digest of the parsed unique records in `statistics.json`. Legacy batches without this verification, failed records and changed records are blocked before Google authentication. Generate a fresh successful batch to establish verified outputs. Existing spreadsheet history stays unchanged. After a processing failure, standalone sync can only target a previously verified success. Check its timestamps first.

If only the Sheets transfer failed, keep the successful local files and retry standalone sync after fixing access. The existing duplicate check still compares all four cells.

## Google Sheets dashboard

Use the same virtual environment, ADC impersonation and `GOOGLE_SHEET_URL` as the exporter. Preview locally with `python format_dashboard.py --dry-run`. This checks the CSV and builds sample requests for US and Latvian locales without authenticating or changing the spreadsheet.

After approval, `python format_dashboard.py --apply` makes live changes. It validates the four headers and submits a single batch to format **Activity Log** and create or refresh **Dashboard**. It does not upload the CSV or run Ollama. An existing Dashboard without the formatter's ownership marker stops the update. Keep the generated dashboard area reserved for the formatter.

The dashboard counts logged operations across all synced batches. Each customer ticket can generate several operations. Active employees are configured IDs with at least one entry. Exact completed statuses count toward the completion rate. Statuses starting with failed or error count as failures. Other statuses, including skipped and completed with issues, appear in the amber warning group.

The formatter selects formula separators from the spreadsheet locale. Open-ended formulas feed the role table, horizontal bar chart and status doughnut automatically after sync. Role names come from `agency.json`. Reapply after role or spreadsheet locale changes. The formatter refreshes its own rules and charts while leaving activity cell values intact.

## Daily email report

The local `daily_report.txt` describes one batch. The spreadsheet’s Apps Script builds the email from **Activity Log** rows for the current date in `Europe/Riga`. Multiple runs on the same day can produce more than 62 entries. An approval means the draft passed review, not that the customer’s case was resolved.

1. Open **Extensions → Apps Script** in the spreadsheet. If restoring the project, copy the report script into `Code.gs`. The bound script is managed separately from the Python launcher.
2. Run `previewDailyReport()` and check the execution log. This reads the sheet without sending mail.
3. Under **Triggers**, check for an existing trigger for `sendDailyReport`. If missing, create a daily time-driven trigger for a time after the Windows run and authorize it with the account that should receive the report.
4. The email goes to the account running the trigger. It includes active employees, completed, failed and other operations, the completion rate and a dashboard link. Running `sendDailyReport()` manually sends an additional email.

## Windows daily simulation

The launcher replays the same ten fictional tickets. Reports and synced activity rows label the scheduled simulation. Counts measure repeated operations, never new customers. The launcher sends no email. Existing Apps Script triggers run independently.

### Prepare and run manually

1. Use the Windows account with working ADC, editor access and local Ollama. Keep the project and its Python 3.12 virtual environment together.
2. Copy `.env.example` to `.env` only if no local file exists. Replace the placeholder with your spreadsheet URL. Limit file access to the task account. The launcher reads only `GOOGLE_SHEET_URL` as text. A nonempty environment variable takes precedence. The file persists after closing CMD. Standalone Sheets commands still require the environment variable.
3. Ensure Ollama is running with `qwen3:8b` available. For offline validation use `.venv\Scripts\python.exe -m unittest`.
4. When ready for **live inference and Sheets writes**, run `.\run_daily.bat` from PowerShell or double-click it. It runs `main.py --mode ollama --limit 10 --sync-sheets` with the project interpreter. Keep the manual process open until it finishes. Logs are in `logs/daily_*.log`.

### Optional Windows Task Scheduler setup

1. Open Task Scheduler and choose **Create Task**. Name it **CyberGuard Agency - Daily Automation**. Select the same Windows account used above. Use **Run only when user is logged on** for desktop Ollama. No CMD window needs to stay open. For logged-out operation, first ensure Ollama and ADC are available in that account's background session.
2. Under **Triggers**, set a daily start time (19:00 in this installation). Ensure the PC is available and Ollama is running.
3. Under **Actions**, select **Start a program**. Use `cmd.exe` with arguments `/d /c run_daily.bat`. In **Start in**, enter the full project folder path without quotes. The batch file resolves all project files relative to itself.
4. Under **Settings**, choose **Do not start a new instance** if already running. Leave automatic retries off to avoid replaying a batch after a sync failure. Windows CLI runs also share an OS file lock.

To pause future runs, select the task in **Task Scheduler Library** and choose **Disable**. This leaves an active run alone. To stop scheduled email separately, open **Extensions → Apps Script → Triggers** in the spreadsheet as the trigger creator. Record the schedule, then use the email trigger's menu to **Delete trigger**. Recreate it to resume email. Other owners must manage their own triggers.

### Troubleshooting

Check the latest log and Task Scheduler's Last Run Result. Codes below are decimal.

| **Code** | **Action**                                                                                                                   |
| -------- | ---------------------------------------------------------------------------------------------------------------------------- |
| 0        | Simulation and sync completed.                                                                                               |
| 10       | Check the project folder, log write access and virtual environment. A missing interpreter is recorded in `logs/startup.log`. |
| 11       | Check the URL in the task account's environment or project `.env`.                                                           |
| 12       | Start Ollama and check its local service on port 11434.                                                                      |
| 13       | Check that the task account can see `qwen3:8b` in the local model list.                                                      |
| 14       | Wait for the active workflow. The lock file can remain after exit.                                                           |
| 15       | Check the failed batch diagnostics, output permissions and disk space.                                                       |
| 16       | Check ADC, editor access, worksheet headers and connectivity. Retry only the standalone sync.                                |
| 17       | Free GPU or system memory before starting again. Check other GPU workloads and restart local Ollama if necessary.            |
| 18       | Check Ollama server logs for HTTP or model server errors.                                                                    |
| 19       | Check the loopback connection and local server availability.                                                                 |
| 20       | Check model load time and GPU pressure after a timeout.                                                                      |
| 21       | Check the inference response format and local model configuration.                                                           |
