"""Build the demo pages shipped with the skill: demo.html and demo-history.html.

Everything is invented: a fictional project, fixed dates and seeded numbers. The pages go through the
same draft parser, validator, record builder and renderer as a real audit, so they show the real
report. This script never reads transcripts, settings or audit history, and never writes outside the
output folder. Rebuild after changing render.py:  python3 scripts/build_demo.py
"""
from __future__ import annotations

import argparse
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import render
import store
import tokens
from common import DIMENSIONS

ROOT = Path("/work/northwind-demo")
MODELS = [("claude-opus-5-5", .52), ("claude-sonnet-5-5", .42), ("claude-haiku-5-5", .06)]
AREAS = [("services/api", .34), ("web/app", .26), ("infra", .13), ("docs", .09), ("tools/dashboard", .08), ("no file activity", .10)]
SKILLS = [("(no skill active)", .86), ("pr-review", .06), ("release-notes", .04), ("deploy-runbook", .04)]
SESSIONS = [("services/api", "pr-review"), ("web/app", ""), ("services/api", ""), ("infra", "deploy-runbook"), ("web/app", ""),
            ("tools/dashboard", ""), ("services/api", "pr-review"), ("docs", "release-notes"), ("web/app", ""), ("infra", ""),
            ("services/api", ""), ("docs", "")]
# (date, requests scale, median start context, median peak context, /context categories, deferred, skills, launch tokens)
AUDITS = [
    ("2026-11-10T09:30:00+00:00", 1.00, 96_400, 212_000, (9400, 7600, 11900), 412_000, 41, 6_900),
    ("2026-11-24T10:05:00+00:00", 0.93, 88_200, 204_000, (7100, 6500, 12200), 398_000, 41, 6_100),
    ("2026-12-08T09:42:00+00:00", 0.90, 71_300, 176_000, (4300, 5200, 9900), 187_000, 36, 5_200),
]
DAY_PATTERN = [.9, 1.2, 1.1, .3, 0, 0, 1.0, 1.4, 1.2, 1.0, .6, 0, 0, .8]  # 14 days, a quiet weekend each week


def build_tokens(index: int, end: datetime) -> dict[str, Any]:
    _, scale, start, peak, _, _, _, _ = AUDITS[index]
    rng = random.Random(40 + index)
    days = [(end - timedelta(days=13 - n)).date().isoformat() for n in range(14)]
    weights = [w * (0.85 + rng.random() * .3) for w in DAY_PATTERN]
    requests = round(5100 * scale)
    shares = [w / sum(weights) for w in weights]
    per_request = {"input": 9, "write_5m": 120, "write_1h": 5_100, "read": round(peak * 1.05), "output": 1_080}
    totals: dict[str, Any] = {"requests": requests, **{k: 0 for k in tokens.KINDS}, "usd": 0.0}
    usd_kind = dict.fromkeys(tokens.KINDS, 0.0)
    by_model, avg_usd = [], 0.0
    for model, share in MODELS:
        n = round(requests * share)
        one = tokens.price(model, per_request)
        row = {"model": model, "requests": n, "output": per_request["output"] * n, "usd": round(sum(one.values()) * n, 4),
               "effort": {"medium": n}}
        by_model.append(row)
        for kind in tokens.KINDS:
            totals[kind] += per_request[kind] * n
            usd_kind[kind] += one[kind] * n
        avg_usd += row["usd"]
    totals["usd"] = round(avg_usd, 4)
    by_day = [{"day": d, "requests": round(requests * s), "usd": round(avg_usd * s, 4)} for d, s in zip(days, shares) if s > .001]

    def rows(label: str, items: list[tuple[str, float]]) -> list[dict[str, Any]]:
        return [{label: name, "requests": round(requests * s), "output": round(totals["output"] * s), "usd": round(avg_usd * s, 4)}
                for name, s in items]

    sessions = []
    for number, (area, skill) in enumerate(SESSIONS):
        cost = avg_usd * (.09 - number * .006) * (.9 + rng.random() * .2)
        first = round(start * (.93 + rng.random() * .14))
        sessions.append({"session": f"{rng.getrandbits(32):08x}", "date": days[min(13, 1 + number)], "area": area,
                         "requests": round(requests * (.05 - number * .003)), "usd": round(cost, 4), "start_context": first,
                         "peak_context": round(peak * (.88 + rng.random() * .2)), "compactions": rng.choice([0, 1, 1, 2, 3]),
                         "skills": [skill] if skill else []})
    sessions.sort(key=lambda s: -s["usd"])
    return {"method": tokens.METHOD, "window_days": 14, "since": days[0], "until": days[-1], "oldest_transcript": "2026-10-19",
            "sessions": 71 - index * 4, "active_days": len(by_day), "totals": totals,
            "usd_by_kind": {k: round(v, 4) for k, v in usd_kind.items()}, "usd_per_active_day": round(avg_usd / len(by_day), 4),
            "median_start_context": start, "median_peak_context": peak, "cache_rebuilds": {"count": 14 - index * 4, "tokens_rewritten": 2_100_000},
            "compactions": 31 - index * 7, "by_model": by_model, "by_thread": [], "by_area": rows("area", AREAS),
            "by_active_skill": rows("skill", SKILLS), "by_day": by_day, "top_sessions": sessions,
            "unpriced_requests": {}, "prices_as_of": tokens.PRICES_AS_OF}


def build_evidence(index: int, created: datetime) -> dict[str, Any]:
    _, _, _, _, (mcp, memory, skills), deferred, skill_count, launch = AUDITS[index]
    categories = {"System prompt": 2700, "MCP tools": 1600, "MCP server instructions": mcp, "Custom agents": 900,
                  "Memory files": memory, "Skills": skills}
    plan = {"mode": "quick", "dimensions": list(DIMENSIONS), "root": str(ROOT), "days": 14, "save": True, "paths": []}
    ran = [{"name": n, "status": "run", "note": ""} for n in ("claude doctor", "/context", "/skill-doctor", "/usage")]
    return {"plan": plan, "diagnostics": ran, "context": {"categories": categories, "total": sum(categories.values()), "deferred": deferred},
            "inventory": {"launch_est_tokens": launch, "skills": [{"name": f"skill-{n}"} for n in range(skill_count)],
                          "instructions": [{"file": "CLAUDE.md", "loads": "launch", "est_tokens": launch}]},
            "tokens": build_tokens(index, created)}


def finding(dim: str, check: str, subject: str, title: str, impact: str, conf: str, basis: str,
            evidence: list[tuple[str, str]], why: str, action: str, trade: str) -> str:
    lines = [f"finding: {dim}/{check} | {subject}", f"title: {title}", f"impact: {impact}", f"confidence: {conf}", f"basis: {basis}"]
    lines += [f"evidence: {source} | {detail}" for source, detail in evidence]
    return "\n".join(lines + [f"why: {why}", f"action: {action}", f"trade-off: {trade}"])


F_CONTEXT = finding("tokens", "launch-context", "workspace", "Sessions start with far more context than the standing setup explains", "high", "medium", "demonstrated",
                    [("usage.median_start_context", "Sessions open at {start} tokens"), ("/context", "A fresh session reports {standing} tokens before any work")],
                    "Every request in every session carries this context, and cache reads on it make up most of the token volume.",
                    "Find which connectors and plugins load at start in interactive sessions, turn off the ones no recent session used, and measure the start size again.",
                    "A turned-off connector has to be re-enabled before its next use.")
F_SKILL = finding("skills", "global-scope", "~/.claude/skills/deploy-runbook", "A deployment skill listed in every project serves one repository", "medium", "high", "demonstrated",
                  [("~/.claude/skills/deploy-runbook/SKILL.md", "Mentions only services/api and the staging cluster"), ("/skill-doctor", "Used 4 times in 30 days, all in services/api")],
                  "Its listing is paid for in every session, including projects that cannot use it.",
                  "Move the skill into services/api/.claude/skills/ so it loads only there.", "None found. It stays available where it is used.")
F_DUP = finding("prompts", "duplicate-rule", "docs/agents/review.md", "Review checklist is kept in two files that load together", "medium", "high", "demonstrated",
                [("CLAUDE.md:41", "Pull request checklist, 12 items"), ("docs/agents/review.md:3", "The same 12 items, with two wording differences")],
                "The two copies already disagree on one item, so an agent can follow either.", "Keep the checklist in docs/agents/review.md and replace the one in CLAUDE.md with a one-line pointer.",
                "Sessions that never review code no longer see the checklist at start.")
F_PERM = finding("config", "permissions", ".claude/settings.local.json", "An interpreter rule allows any Python command without asking", "medium", "high", "demonstrated",
                 [(".claude/settings.local.json", "Bash(python3 *) is as broad as Bash(*)")],
                 "Instructions hidden in a fetched page or file could run code without a prompt.", "Replace it with rules for the three scripts you run most.", "More prompts for one-off scripts.")
F_INFRA = finding("slop", "unproven-infrastructure", "tools/dashboard", "A metrics dashboard has no readers and no recent change to a decision", "low", "medium", "suspected",
                  [("tools/dashboard", "No commits in 6 weeks"), ("CLAUDE.md:58", "Still tells agents to update it after every release")],
                  "Agents spend a step per release keeping it current.", "Ask whether anyone opens it. If not, archive the folder and drop the instruction.", "The history it records would stop growing.")
F_STALE = finding("prompts", "stale-reference", "docs/ARCHITECTURE.md", "Architecture doc points to a service that was renamed", "low", "high", "demonstrated",
                  [("docs/ARCHITECTURE.md:22", "Refers to services/billing, which is now services/payments")], "Agents searching for the old name find nothing.",
                  "Update the three references.", "None found.")
F_READS = finding("workflows", "repeated-reads", "services/api/openapi.yaml", "The same large API spec is read in full several times per session", "medium", "medium", "suspected",
                  [("usage.repeat_reads", "openapi.yaml read again with no edit in between, in 5 of 9 sessions touching services/api")],
                  "About 18k tokens per read, added to a context that is already large.", "Add one line to the API instructions: read only the relevant path section.",
                  "Agents may miss a cross-reference in a part they did not read.")
F_BLOAT = finding("slop", "doc-bloat", "docs/decisions", "Decision records restate the code they describe", "low", "medium", "suspected",
                  [("docs/decisions", "31 records averaging 140 lines; 9 mostly restate the implementation")], "They are searched, rarely read, and often out of date.",
                  "Archive the nine restating records and keep the ones that explain why.", "Some history becomes harder to find.")


def draft(audit: int) -> str:
    start, standing = AUDITS[audit][2], sum(build_evidence(audit, datetime.now())["context"]["categories"].values())
    context = F_CONTEXT.replace("{start}", f"{start:,}").replace("{standing}", f"{standing:,}")
    findings = [[context, F_SKILL, F_DUP, F_PERM, F_STALE], [context, F_SKILL, F_PERM, F_INFRA, F_STALE],
                [context, F_DUP, F_PERM, F_INFRA, F_READS, F_BLOAT]][audit]
    head = [
        "summary: " + ["This is a demo built from invented data for a fictional project. The main finding is that sessions begin with a large context, and a global skill and a duplicated checklist add to it.",
                       "Demo with invented data. Progress since the last audit: the duplicated checklist is resolved. Session start size has barely moved, so it remains the main finding.",
                       "Demo with invented data. Session start size is down 26% since the first audit after connectors were switched off. The duplicated checklist is back, and the skill that served one repository is resolved."][audit],
        "limitation: Everything on this page is invented to show the layout. Nothing was measured.",
        "limitation: Two of the nine projects were sampled, not read in full.",
        "question: Is the dashboard still used by anyone?" if audit else "question: Which connectors are needed in daily work?"]
    cover = {"prompts": "Launch files and 6 of 14 project files", "skills": "All 41 skills and 3 plugins", "tokens": "Transcripts from the last 14 days",
             "slop": "Sampled: services/api and tools", "workflows": "Tool results and repeated reads in 9 sessions", "config": "Settings, hooks and permissions"}
    lines = head + [f"coverage {d}: {'partial' if d == 'slop' else 'assessed'} | {note}" for d, note in cover.items()]
    if audit == 1:
        lines.append("resolved prompts.duplicate-rule.PLACEHOLDER: The checklist is now only in docs/agents/review.md.")
    if audit == 2:
        lines.append("resolved skills.global-scope.PLACEHOLDER: deploy-runbook now lives under services/api/.claude/skills and no longer appears in the user listing.")
        lines.append("diagnostic /doctor prompt-audit: user_supplied | Run by the user before this audit")
    return "\n".join(lines) + "\n\n" + "\n\n".join(findings) + "\n"


def build(out: Path) -> list[Path]:
    from common import finding_id
    records: list[dict[str, Any]] = []
    decisions: dict[str, Any] = {}
    for number, spec in enumerate(AUDITS):
        created = datetime.fromisoformat(spec[0])
        evidence = build_evidence(number, created)
        text = draft(number)
        for dim, check, subject in (("prompts", "duplicate-rule", "docs/agents/review.md"), ("skills", "global-scope", "~/.claude/skills/deploy-runbook")):
            text = text.replace(f"{dim}.{check}.PLACEHOLDER", finding_id(dim, check, subject, ROOT))
        parsed, errors = store.parse_draft(text)
        errors += store.validate(parsed, evidence["plan"], store.ledger(records), ROOT)
        if errors:
            raise SystemExit("Demo draft is invalid:\n- " + "\n- ".join(errors))
        record = store.build_record(parsed, evidence, records, ROOT, created)
        records.append(record)
        if number == 0:
            accepted = next(f for f in record["findings"] if f["check"] == "permissions")
            decisions[accepted["id"]] = {"title": accepted["title"], "impact": accepted["impact"], "decided": "2026-11-11",
                                         "reason": "Needed for the daily release scripts"}
    latest = records[-1]
    out.mkdir(parents=True, exist_ok=True)
    earlier = out / "demo-earlier"
    earlier.mkdir(exist_ok=True)
    written = [out / "demo.html"]
    written[0].write_text(render.report(latest, decisions), encoding="utf-8")
    index = render.index(records, store.ledger(records), decisions)
    for record in records:
        target = "demo.html" if record is latest else f"demo-earlier/{record['id']}.html"
        index = index.replace(f'href="reports/{record["id"]}.html"', f'href="{target}"')
        if record is not latest:
            path = earlier / f"{record['id']}.html"
            path.write_text(render.report(record, decisions), encoding="utf-8")
            written.append(path)
    (out / "demo-history.html").write_text(index, encoding="utf-8")
    return written + [out / "demo-history.html"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1], help="folder to write the demo files to")
    for path in build(parser.parse_args().out):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
