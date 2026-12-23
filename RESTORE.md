# Restore CyberGuard Support Agency on Windows

## What this backup covers

The private source backup contains the Python workflow, launcher, tests, documentation, approved guidance, fictional tickets, eight role files and eight installed employee templates with manifests. It omits employee upgrade caches, runtime state, credentials, the virtual environment, model weights, logs and generated reports. Keep any required historical reports in a separate secure backup.

The Google spreadsheet, dashboard data, bound Apps Script, triggers, Windows scheduled tasks and Google Cloud access settings live outside Git. Check the original services separately before enabling automation. A clone alone cannot recover them.

## Restore and check the files

1. Install Git for Windows and Python 3.12 with the Python launcher. Sign in to an account with access to the private repository using Git Credential Manager. Never put a token in the URL.
2. After a private backup has been pushed, open PowerShell in a trusted parent directory. Replace the example owner and repository name with the actual private location.

```powershell
git clone https://github.com/OWNER/CyberGuard-Agency.git
Set-Location CyberGuard-Agency
git status --short
git ls-files -- '*/.installed.json'
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest
```

Expect a clean checkout and eight manifests. The role configuration uses those files even though the original employee ignore rules hide them in an untracked installation. Keep them tracked. The tests mock external services. Avoid running the standalone connection test during offline validation.

## Reconnect only the services you need

- For local inference, install Ollama and obtain the exact model with `ollama pull qwen3:8b`. Check `ollama list` and available GPU memory before running live workloads.
- For Sheets, install Google Cloud CLI and reestablish Application Default Credentials using the authorized impersonated service account. Use `gcloud auth application-default login --impersonate-service-account=SERVICE_ACCOUNT_EMAIL` with the correct account. Keep credentials outside the checkout. Verify the account has editor access to the intended spreadsheet.
- Create a new local `.env` from `.env.example` and set the spreadsheet URL privately. The launcher reads this file. Standalone commands use the process environment. Never commit the populated file.
- Read [README.md](README.md) before any live operation. The first successful workflow creates fresh local output. Avoid syncing a test batch. Confirm any existing Apps Script email triggers and disable the old PC's task before considering a replacement schedule.

## Before future backups

Review `git status --short`, `git diff --cached --stat` and staged content privately. Check for credentials and real customer information, including changes to tracked fixtures. Ignore rules cannot protect files already tracked. Keep the GitHub repository private and verify the destination before any push.
