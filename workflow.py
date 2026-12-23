import re
from collections import Counter
from typing import Protocol


class LocalModel(Protocol):
    """Future offline adapter. No model is loaded in test mode."""
    def draft(self, sanitized_text: str, guidance: str) -> str: ...


def intake(source, number, kb):
    if source.get("simulated") is not True:
        raise ValueError("Simulation required")
    text = source["subject"] + "\n" + source["body"]
    return {"id": f"CG-{number:06d}", "raw": text}


PATTERNS = {
    "EMAIL": r"[\w.+-]+@[\w.-]+",
    "PHONE": r"\+?\d[\d ()-]{7,}\d",
    "ID": r"\bCGF\d+\b",
    "SECRET": r"(?:password|code|token)\s*[:=]\s*\S+",
}


def privacy(ticket, number, kb):
    text = ticket["raw"]
    for label, pattern in PATTERNS.items():
        text = re.sub(pattern, f"[{label}]", text, flags=re.I)
    return {"text": text.strip()}


RULES = [
    ("bank email", "bank", "security", "high"),
    ("attachment", "attachment", "security", "medium"),
    ("online shop", "shopping", "security", "medium"),
    ("password reset", "reset", "access", "low"),
    ("cannot sign in", "access", "access", "medium"),
    ("expected notification", "notice", "other", "low"),
]


def triage(ticket, number, kb):
    text = ticket["text"].lower()
    for phrase, topic, category, urgency in RULES:
        if phrase in text:
            if "enabled macros" in text:
                urgency = "high"
                phrase = "enabled macros"
            return dict(topic=topic, category=category, urgency=urgency, reason=phrase)
    return dict(topic="unknown", category="other", urgency="low",
                reason="Insufficient detail")


def research(ticket, number, kb):
    topic = ticket["topic"]
    return {"article": topic, "guidance": kb[topic].strip()}


INTRO = "Thanks for getting in touch. "


def write_response(ticket, number, kb):
    return {"draft": INTRO + ticket["guidance"]}


def review(ticket, number, kb):
    draft = ticket["draft"]
    if (ticket["article"] != ticket["topic"]
            or draft != INTRO + kb[ticket["topic"]].strip()
            or any(re.search(p, draft, re.I) for p in PATTERNS.values())):
        raise ValueError("Draft needs revision")
    status = "needs clarification" if ticket["topic"] == "unknown" else "draft approved"
    return {"status": status}


STAGES = [
    ("customer-satisfaction-employee", intake, ("id", "raw")),
    ("web-dev-employee", privacy, ("text",)),
    ("gtm-engineer", triage, ("topic", "category", "urgency", "reason")),
    ("seo-employee", research, ("article", "guidance")),
    ("social-media-employee", write_response, ("draft",)),
    ("ad-manager-employee", review, ("status",)),
]
ANALYST = "sales-employee"


def counts(tickets):
    result = {"total": len(tickets)}
    for key in ("category", "urgency", "status"):
        result[key] = dict(Counter(t.get(key, "unclassified") for t in tickets))
    return result


def analyze(tickets):
    if len({t["id"] for t in tickets}) != len(tickets):
        raise ValueError("Duplicate ticket")
    return {**counts(tickets), "unresolved": [
        {"id": t["id"], "reason": t["status"], "owner": t.get("owner", "chief-of-staff")}
        for t in tickets if t["status"] != "resolved"
    ]}


def manage(tickets, analysis):
    issues = []
    for ticket in tickets:
        for agent, _, fields in STAGES:
            state = ticket["tasks"].get(agent, "missing")
            # Raw input is deliberately discarded after redaction.
            if state == "completed" and any(not ticket.get(k) for k in fields if k != "raw"):
                state = "missing output"
            if state != "completed":
                issues.append(f"{ticket['id']} {agent} {state}")
    totals = counts(tickets)
    if not analysis or any(analysis.get(k) != v for k, v in totals.items()) or (
        analysis.get("unresolved") != analyze(tickets)["unresolved"]
    ):
        issues.append(f"{ANALYST} failed or missing analysis")
    return {**totals, "issues": issues, "all_seven_complete": not issues}
