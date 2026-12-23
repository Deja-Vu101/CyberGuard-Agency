import argparse
import os
import daily
import csv
import tempfile
import shutil
from time import perf_counter
from urllib.error import HTTPError, URLError
import ollama_client as ai
import json
from datetime import datetime, timezone
from pathlib import Path

from google_sheets import HEADER, export_log, fingerprint
from workflow import ANALYST, STAGES, analyze, manage, intake

ROOT = Path(__file__).parent
MODE = "Rule-based test mode"


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8-sig"))


def configuration():
    config = read("agency.json")
    roles = {}
    for employee in config["employees"]:
        agent = employee["id"]
        manifest = read(Path(agent) / ".installed.json")
        instructions = (ROOT / employee["instructions"]).read_text(encoding="utf-8")
        if manifest["slug"] != agent or instructions.splitlines()[0] != "# " + employee["role"]:
            raise ValueError(f"Role mismatch for {agent}")
        roles[agent] = employee["role"]
    if set(roles) != {a for a, _, _ in STAGES} | {ANALYST, config["manager"]}:
        raise ValueError("Check employee assignments")
    return config, roles


def failure(error):
    detail = type(error).__name__
    if isinstance(error, ai.InvalidResponse):
        detail += " " + str(error)
    elif isinstance(error, HTTPError):
        detail += f" HTTP {error.code}"
    elif isinstance(error, URLError):
        detail += " " + str(error.reason)
    return f"failed ({detail})"


def save_results(directory, rows, tickets, stats, report):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "activity_log.csv").open("w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows([HEADER, *rows])
    for name, data in [("processed_tickets", {"mode": stats["mode"], "tickets": tickets}),
                       ("statistics", stats)]:
        (directory / f"{name}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    (directory / "daily_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")


def publish(output, rows, tickets, stats, report):
    # Stage all files first. Commit the CSV verification metadata last.
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        stage = Path(temp)
        save_results(stage, rows, tickets, stats, report)
        names = ["processed_tickets.json", "daily_report.txt", "activity_log.csv", "statistics.json"]
        replaced = []
        try:
            for name in names:
                target = output / name
                if target.exists():
                    shutil.copy2(target, stage / (name + ".bak"))
                (stage / name).replace(target)
                replaced.append(name)
        except OSError:
            for name in reversed(replaced):
                backup = stage / (name + ".bak")
                if backup.exists():
                    backup.replace(output / name)
                else:
                    (output / name).unlink()
            raise


def run(output=ROOT / "output", sources=None, kb=None, mode="rule-based-test", limit=None,
        sync_sheets=False, scheduled=False):
    started = perf_counter()
    config, roles = configuration()
    live = mode == "ollama"
    label = f"Ollama {ai.MODEL}" if live else MODE
    if scheduled:
        label = f"{daily.LABEL} | {label}"
    instructions = {e["id"]: (ROOT / e["instructions"]).read_text(encoding="utf-8")
                    for e in config["employees"]}

    def call(agent, task, data, fields):
        if scheduled:
            task += " This scheduled simulation replays fictional tickets. Never count them as new customers."
        return ai.generate(instructions[agent], task, data, fields)

    if sources is None:
        sources = read("data/tickets.json")
    if limit is not None:
        if limit < 1:
            raise ValueError("Positive limit required")
        sources = sources[:limit]
    if kb is None:
        kb = read(Path(config["knowledgeBase"]) / "guidance.json")
    rows = []
    tickets = []

    def failed(stats, report):
        folder = output / "failed"
        folder.mkdir(parents=True, exist_ok=True)
        prefix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ_")
        dest = Path(tempfile.mkdtemp(prefix=prefix, dir=folder))
        stats["diagnostics"] = str(dest.relative_to(output))
        stats.setdefault("exit_code", 15)
        save_results(dest, rows, tickets, stats, report)
        return stats

    def abort(stage, error):
        message = f"{stage}: {error}"
        return failed(dict(mode=label, total=len(tickets), all_seven_complete=False,
                           issues=[message], exit_code=error.code,
                           processing_seconds=round(perf_counter() - started, 3)),
                      [label, "Batch stopped. Sync blocked.", message])

    if live:
        try:
            ai.preflight()
        except ai.Unavailable as error:
            return abort("Inference preflight", error)

    def record(agent, task, status):
        now = datetime.now(timezone.utc).isoformat()
        elapsed = perf_counter() - stage_start
        rows.append([now, agent, f"{roles[agent]} - {task} | {label} | {elapsed:.3f}s", status])

    for number, source in enumerate(sources, 1):
        ticket = {"id": f"CG-{number:06d}", "tasks": {}}
        for agent, function, fields in STAGES:
            stage_start = perf_counter()
            state = "skipped"
            if "owner" not in ticket:
                try:
                    if live:
                        result = ai.specialist(call, agent, ticket, source, kb)
                    else:
                        result = function(source if function is intake else ticket, number, kb)
                    if not all(result.get(field) for field in fields):
                        raise ValueError("Missing output")
                    ticket.update(result)
                    state = "completed"
                except ai.Unavailable as error:
                    state = f"failed ({error})"
                    record(agent, ticket["id"], state)
                    ticket.pop("raw", None)
                    ticket["tasks"][agent] = state
                    ticket.update(status="blocked", owner=agent)
                    tickets.append(ticket)
                    return abort(agent, error)
                except Exception as error:
                    state = failure(error)
                    ticket.update(status="blocked", owner=agent)
            ticket["tasks"][agent] = state
            record(agent, ticket["id"], state)
            if "text" in fields:
                ticket.pop("raw", None)
        tickets.append(ticket)

    analysis = None
    stage_start = perf_counter()
    try:
        computed = analyze(tickets)
        if live:
            computed.update(call(ANALYST, "Interpret Python totals and identify unresolved issues. "
                                 "Use only provided numbers. No case is resolved by approval.",
                                 {"tickets": tickets, "statistics": computed}, {"interpretation": None}))
        analysis = computed
        record(ANALYST, "Calculate statistics and list open cases", "completed")
    except ai.Unavailable as error:
        record(ANALYST, "Analyze batch", f"failed ({error})")
        return abort(ANALYST, error)
    except Exception as error:
        record(ANALYST, "Calculate statistics and list open cases", failure(error))

    stage_start = perf_counter()
    stats = {}
    try:
        stats = manage(tickets, analysis)
        if live:
            stats.update(call(config["manager"], "Review the six per-ticket outputs and analyst "
                              "interpretation. Write a daily brief covering progress, urgency, "
                              "missing work and next actions. Distinguish approval from resolution.",
                              {"tickets": tickets, "analysis": analysis, "checks": stats,
                               "activity": rows}, {"brief": None}))
        state = "completed" if stats["all_seven_complete"] else "completed with issues"
        record(config["manager"], "Verify seven roles and summarize batch", state)
    except ai.Unavailable as error:
        record(config["manager"], "Review batch", f"failed ({error})")
        return abort(config["manager"], error)
    except Exception as error:
        record(config["manager"], "Verify seven roles and summarize batch", failure(error))
        stats.setdefault("all_seven_complete", False)
        stats.setdefault("issues", []).append("Manager " + failure(error))
    stats.update(mode=label, unresolved=analysis.get("unresolved") if analysis else None,
                 processing_seconds=round(perf_counter() - started, 3))
    if live and analysis:
        stats["interpretation"] = analysis["interpretation"]
    report = [config["name"], label, f"Daily summary {rows[-1][0][:10]} UTC",
              "Current batch only. Approved drafts remain open until simulated resolution."]
    for key in ("total", "category", "urgency", "status", "all_seven_complete"):
        report.append(f"{key.replace('_', ' ').title()} = {stats.get(key, 'unavailable')}")
    report.extend(stats["issues"])
    for key in ("interpretation", "brief"):
        if key in stats:
            report.append(key.title() + " - " + stats[key])
    report.append("Open cases and owners")
    for case in stats["unresolved"] or []:
        report.append("{id} - {reason} - {owner}".format(**case))
    if not live:
        report.append("Review blocked cases and check draft outcomes locally.")
    if (not tickets or stats["issues"] or not stats["all_seven_complete"]
            or len(rows) != len(tickets) * len(STAGES) + 2
            or any(row[3] != "completed" for row in rows)):
        if not stats["issues"]:
            stats["issues"].append("Incomplete or empty batch")
        return failed(stats, report + ["Sync blocked."])
    stats["activity_sha256"] = fingerprint(rows)
    try:
        publish(output, rows, tickets, stats, report)
    except OSError:
        stats.pop("activity_sha256")
        stats["issues"].append("Unable to publish output. Check disk space and file locks.")
        return failed(stats, report + stats["issues"])
    if sync_sheets:
        stats["sync_failed"] = bool(export_log(output / "activity_log.csv", dry_run=False))
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["rule-based-test", "ollama"])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--sync-sheets", action="store_true", help="Append the finished activity log to Google Sheets")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    scheduled = os.environ.get("CYBERGUARD_DAILY") == "1"

    def execute():
        start = perf_counter()
        summary = run(mode=args.mode or read("agency.json")["mode"], limit=args.limit, sync_sheets=args.sync_sheets,
                      scheduled=scheduled)
        print(summary["mode"], summary.get("total"), "tickets,", len(summary["issues"]), "issues",
              f"{perf_counter() - start:.3f}s total")
        if summary.get("diagnostics"):
            print(summary["issues"][0], "Diagnostics: output/" + summary["diagnostics"])
            return summary["exit_code"]
        if summary.get("sync_failed"):
            return 16
        if summary["issues"] or summary.get("sync_failed"):
            return 15 if scheduled else 1
        return 0

    if os.name == "nt":
        raise SystemExit(daily.launch(execute, scheduled))
    raise SystemExit(execute())
