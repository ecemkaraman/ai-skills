"""Audit history: validate and save audits, track findings over time, remember decisions.

Each audit is one JSON record. Reports and the index are always rebuilt from those records.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import render
from common import (CHECKS, DIMENSIONS, LEVELS, SCHEMA, finding_id, normalize_subject, scrub, workspace_dir)

COVERAGE = ["assessed", "partial", "not_assessed"]


def load(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write(path: Path, text: str) -> None:
    """Replace atomically so an interrupted run cannot corrupt history."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def audits(folder: Path) -> list[dict[str, Any]]:
    return [load(p, {}) for p in sorted((folder / "audits").glob("*.json"))]


def ledger(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Fold audits, oldest first, into the latest known state of every finding."""
    state: dict[str, dict[str, Any]] = {}
    for record in records:
        day = record["created"][:10]
        for finding in record["findings"]:
            first = state.get(finding["id"], {}).get("first_seen", day)
            state[finding["id"]] = {**finding, "state": "open", "first_seen": first, "last_seen": day}
        for item in record["resolved"]:
            if item["id"] in state:  # its original audit may have been deleted by the user
                state[item["id"]].update(state="resolved", resolved_on=day)
    return state


FINDING_FIELDS = {"title": "title", "impact": "impact", "confidence": "confidence", "basis": "basis",
                  "why": "impact_note", "action": "recommendation", "trade-off": "trade_off"}


def parse_draft(text: str) -> tuple[dict[str, Any], list[str]]:
    """Read the line format in references/draft-format.md.

    Plain lines rather than JSON because Claude Code's shell checks reject JSON inside a command,
    and passing it through a file would need the Write tool that audits deliberately give up.
    """
    draft: dict[str, Any] = {"summary": "", "findings": [], "resolved": [], "coverage": {}, "diagnostics": [],
                             "open_questions": [], "limitations": []}
    errors: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        key, colon, value = (part.strip() for part in line.partition(": "))
        head, _, name = key.partition(" ")
        left, _, right = (part.strip() for part in value.partition(" | "))
        finding = draft["findings"][-1] if draft["findings"] else None
        if not colon:
            errors.append(f"line {number}: expected 'key: value' on one line")
        elif key == "summary":
            draft["summary"] = value
        elif key == "question":
            draft["open_questions"].append(value)
        elif key == "limitation":
            draft["limitations"].append(value)
        elif head == "coverage" and name:
            draft["coverage"][name] = {"status": left, "note": right}
        elif head == "resolved" and name:
            draft["resolved"].append({"id": name, "evidence": value})
        elif head == "diagnostic" and name:
            draft["diagnostics"].append({"name": name, "status": left, "note": right})
        elif key == "finding":
            dimension, _, check = left.partition("/")
            draft["findings"].append({"dimension": dimension, "check": check, "subject": right, "evidence": []})
        elif finding is not None and key == "evidence":
            finding["evidence"].append({"source": left, "detail": right})
        elif finding is not None and key in FINDING_FIELDS:
            finding[FINDING_FIELDS[key]] = value
        else:
            errors.append(f"line {number}: unknown field {key!r}" + ("" if finding else " before the first finding"))
    return draft, errors


def validate(draft: dict[str, Any], plan: dict[str, Any], known: dict[str, dict[str, Any]], root: Path) -> list[str]:
    """Check the model's draft. Every problem is listed at once so one retry can fix them all."""
    errors: list[str] = []
    if not draft["summary"]:
        errors.append("summary is required")
    coverage = draft.get("coverage") or {}
    for dimension in plan["dimensions"]:
        if (coverage.get(dimension) or {}).get("status") not in COVERAGE:
            errors.append(f"coverage.{dimension}.status must be one of {COVERAGE}")
    seen: set[str] = set()
    for number, finding in enumerate(draft.get("findings") or [], 1):
        where, dimension, check = f"findings[{number}]", finding.get("dimension"), str(finding.get("check"))
        if dimension not in plan["dimensions"]:
            errors.append(f"{where}: dimension {dimension!r} is not in this audit's scope")
            continue
        if check not in CHECKS[dimension] and not (check.startswith("other-") and len(check) > 6):
            errors.append(f"{where}: check {check!r} is not one of {CHECKS[dimension]} or other-<slug>")
        for field in ("subject", "title", "impact_note", "recommendation", "trade_off"):
            if not str(finding.get(field) or "").strip():
                errors.append(f"{where}: {field} is required")
        for field, options in (("impact", LEVELS), ("confidence", LEVELS), ("basis", ["demonstrated", "suspected"])):
            if finding.get(field) not in options:
                errors.append(f"{where}: {field} must be one of {options}")
        evidence = finding.get("evidence")
        if not isinstance(evidence, list) or not evidence or not all(
                isinstance(e, dict) and e.get("source") and e.get("detail") for e in evidence):
            errors.append(f"{where}: evidence needs at least one 'source | detail' line")
        identity = finding_id(dimension, check, str(finding.get("subject") or ""), root)
        if identity in seen:
            errors.append(f"{where}: same dimension, check and subject as an earlier finding; merge them")
        seen.add(identity)
    for item in draft.get("resolved") or []:
        if known.get(item.get("id"), {}).get("state") != "open":
            errors.append(f"resolved: {item.get('id')!r} is not a known open finding")
        elif item["id"] in seen:
            errors.append(f"resolved: {item['id']} is also reported as a finding")
        if not str(item.get("evidence") or "").strip():
            errors.append(f"resolved: {item.get('id')} needs evidence that it was checked")
    return errors


def comparison_key(plan: dict[str, Any], method: Optional[int]) -> str:
    """Measurements are comparable only with the same scope, lookback and counting method."""
    return json.dumps([plan["paths"], plan["days"], method])


def headline(evidence: dict[str, Any]) -> dict[str, Any]:
    usage, context = evidence.get("tokens") or {}, evidence.get("context") or {}
    inventory = evidence["inventory"]
    return {"observed_start_context": usage.get("median_start_context"),
            "observed_peak_context": usage.get("median_peak_context"),
            "usd_per_active_day": usage.get("usd_per_active_day"),
            "standing_context": context.get("total"),
            "launch_instructions": inventory["launch_est_tokens"],
            "skills_configured": len(inventory["skills"])}


def build_record(draft: dict[str, Any], evidence: dict[str, Any], previous: list[dict[str, Any]], root: Path,
                 now: datetime) -> dict[str, Any]:
    plan, known = evidence["plan"], ledger(previous)
    findings = []
    for finding in draft.get("findings") or []:
        identity = finding_id(finding["dimension"], finding["check"], finding["subject"], root)
        old = known.get(identity)
        status = "new" if old is None else "recurring" if old["state"] == "resolved" else "persistent"
        kept = {k: finding[k] for k in ("dimension", "check", "title", "impact", "confidence", "basis", "evidence",
                                        "impact_note", "recommendation", "trade_off")}
        findings.append({"id": identity, "subject": normalize_subject(finding["subject"], root), **kept, "status": status,
                         "first_seen": old["first_seen"] if old else now.date().isoformat()})
    findings.sort(key=lambda f: (LEVELS.index(f["impact"]), f["basis"] != "demonstrated", LEVELS.index(f["confidence"])))
    current = {f["id"] for f in findings}
    resolved = [{"id": r["id"], "evidence": r["evidence"],
                 **{k: known[r["id"]][k] for k in ("title", "dimension", "impact", "first_seen")}}
                for r in draft.get("resolved") or []]
    gone = {r["id"] for r in resolved}
    unchecked = [{k: f[k] for k in ("id", "title", "dimension", "impact", "first_seen", "last_seen")}
                 for i, f in known.items() if f["state"] == "open" and i not in current and i not in gone]
    usage = evidence.get("tokens")
    key = comparison_key(plan, usage["method"] if usage else None)
    baseline = next((r for r in reversed(previous) if r["comparison_key"] == key), None)
    measured = {"headline": headline(evidence), "context": evidence.get("context"), "tokens": usage,
                "launch_files": [r for r in evidence["inventory"]["instructions"] if r["loads"].startswith("launch")]}
    return scrub({
        "schema": SCHEMA, "id": now.strftime("%Y%m%d-%H%M%S") + "-" + plan["mode"], "created": now.isoformat(timespec="seconds"),
        "workspace": root.name, "root": str(root), "mode": plan["mode"], "dimensions": plan["dimensions"],
        "paths": plan["paths"], "days": plan["days"], "comparison_key": key,
        "baseline": {"id": baseline["id"], "created": baseline["created"], "headline": baseline["measurements"]["headline"]} if baseline else None,
        "summary": draft["summary"], "coverage": {d: draft["coverage"][d] for d in plan["dimensions"]},
        "diagnostics": evidence["diagnostics"] + (draft.get("diagnostics") or []),
        "findings": findings, "resolved": resolved, "not_rechecked": unchecked,
        "open_questions": draft.get("open_questions") or [], "limitations": draft.get("limitations") or [],
        "measurements": measured})


def publish(folder: Path, only: Optional[str] = None) -> None:
    """Rebuild reports (all, or one) and the index from saved records and decisions."""
    records, decisions = audits(folder), load(folder / "decisions.json", {})
    for record in records:
        if only in (None, record["id"]):
            write(folder / "reports" / f"{record['id']}.html", render.report(record, decisions))
    write(folder / "index.html", render.index(records, ledger(records), decisions))


def open_rows(folder: Path) -> list[dict[str, Any]]:
    decisions = load(folder / "decisions.json", {})
    return [{**f, "accepted": f["id"] in decisions} for f in ledger(audits(folder)).values() if f["state"] == "open"]


def cmd_prior(args: argparse.Namespace, folder: Path) -> int:
    chosen = set(args.dimensions.split(",")) if args.dimensions else set(DIMENSIONS)
    decisions = load(folder / "decisions.json", {})
    rows = [f for f in open_rows(folder) if f["dimension"] in chosen]
    latest = audits(folder)[-1:]
    print(json.dumps({
        "last_audit": latest[0]["id"] if latest else None,
        "open": [{k: f[k] for k in ("id", "subject", "title", "impact", "last_seen")} for f in rows if not f["accepted"]],
        "accepted": [{"id": i, **{k: d[k] for k in ("title", "impact", "reason")}} for i, d in decisions.items()
                     if i.split(".")[0] in chosen]}, separators=(",", ":")))
    return 0


def cmd_save(args: argparse.Namespace, folder: Path) -> int:
    evidence_dir = args.evidence.resolve()
    evidence = load(evidence_dir / "evidence.json", None)
    if evidence is None:
        print(f"No evidence.json in {evidence_dir}. Run collect.py first.", file=sys.stderr)
        return 2
    root = Path(evidence["plan"]["root"])
    folder = workspace_dir(root)
    draft, problems = parse_draft(sys.stdin.read())
    previous = audits(folder)
    problems += validate(draft, evidence["plan"], ledger(previous), root)
    if problems:
        print("Nothing saved. Fix these and run save again:\n- " + "\n- ".join(problems), file=sys.stderr)
        return 2
    now = datetime.now().astimezone().replace(microsecond=0)
    if previous:  # IDs order the history, so they must always increase
        now = max(now, datetime.fromisoformat(previous[-1]["created"]) + timedelta(seconds=1))
    record = build_record(draft, evidence, previous, root, now)
    decisions = load(folder / "decisions.json", {})
    if evidence["plan"]["save"]:
        write(folder / "audits" / f"{record['id']}.json", json.dumps(record, indent=1))
        publish(folder, record["id"])
        report = folder / "reports" / f"{record['id']}.html"
    else:
        report = Path(tempfile.mkdtemp(prefix="workspace-detox-report-")) / "report.html"
        write(report, render.report(record, decisions))
    if evidence_dir.name.startswith("workspace-detox-"):  # only ever remove our own temporary folder
        shutil.rmtree(evidence_dir)
    counts = {s: sum(render.status_of(f, decisions) == s for f in record["findings"])
              for s in ("new", "persistent", "recurring", "accepted")}
    print(json.dumps({"report": str(report), "index": str(folder / "index.html") if evidence["plan"]["save"] else None,
                      "saved_to_history": evidence["plan"]["save"], **counts, "resolved": len(record["resolved"]),
                      "not_rechecked": len(record["not_rechecked"]),
                      "findings": [{"id": f["id"], "status": render.status_of(f, decisions), "title": f["title"]} for f in record["findings"]]}, indent=1))
    if args.open:
        webbrowser.open(report.as_uri())
    return 0


def cmd_history(args: argparse.Namespace, folder: Path) -> int:
    records = audits(folder)
    if not records:
        print(f"No saved audits for this workspace in {folder}.")
        return 0
    publish(folder)
    for record in records:
        statuses = [f["status"] for f in record["findings"]]
        print(f"{record['id']}  scope={','.join(record['paths']) or 'workspace'}  {record['days']}d  findings={len(statuses)} "
              f"new={statuses.count('new')} recurring={statuses.count('recurring')} resolved={len(record['resolved'])}")
    rows = open_rows(folder)
    print(f"Open now: {sum(not f['accepted'] for f in rows)}. Accepted: {len(load(folder / 'decisions.json', {}))}.\nIndex: {folder / 'index.html'}")
    return 0


def cmd_compare(args: argparse.Namespace, folder: Path) -> int:
    records = audits(folder)
    if args.audits and len(args.audits) != 2:
        print("Give two audit IDs (or unique starts of them), or none for the latest two.", file=sys.stderr)
        return 2
    if args.audits:
        pair = [[r for r in records if r["id"].startswith(wanted)] for wanted in args.audits]
        if any(len(matches) != 1 for matches in pair):
            print("Each ID must match exactly one audit. Run history to list them.", file=sys.stderr)
            return 2
        older, newer = sorted((m[0] for m in pair), key=lambda r: r["id"])
    elif len(records) < 2:
        print("Comparison needs two saved audits.")
        return 0
    else:
        older, newer = records[-2:]
    before, after = ({f["id"]: f for f in r["findings"]} for r in (older, newer))
    between = [r for r in records if older["id"] < r["id"] <= newer["id"]]
    state = ledger([r for r in records if r["id"] <= newer["id"]])
    resolved = {item["id"] for r in between for item in r["resolved"]}
    print(f"{older['id']} -> {newer['id']}")
    for label, ids in (
            ("Added", [i for i in after if i not in before]), ("Still open", [i for i in after if i in before]),
            ("Verified resolved", [i for i in before if i not in after and i in resolved and state[i]["state"] == "resolved"]),
            ("Not assessed in the later audit", [i for i in before if i not in after and state[i]["state"] == "open"])):
        print(f"{label}: {len(ids)}" + "".join(f"\n  {i}  {(after.get(i) or before.get(i))['title']}" for i in ids))
    if older["comparison_key"] != newer["comparison_key"]:
        print("Measurements not compared: scope, lookback or counting method differs.")
        return 0
    for name, label, _ in render.HEADLINES:
        a, b = older["measurements"]["headline"].get(name), newer["measurements"]["headline"].get(name)
        if a is not None and b is not None:
            print(f"{label}: {a:,} -> {b:,}" + (f" ({(b - a) / a:+.0%})" if a else ""))
    return 0


def cmd_accept(args: argparse.Namespace, folder: Path) -> int:
    decisions, finding = load(folder / "decisions.json", {}), ledger(audits(folder)).get(args.id)
    if finding is None:
        print(f"No finding {args.id} in this workspace's history.", file=sys.stderr)
        return 2
    decisions[args.id] = scrub({"title": finding["title"], "impact": finding["impact"], "reason": args.reason,
                                "decided": datetime.now().date().isoformat()})
    write(folder / "decisions.json", json.dumps(decisions, indent=1))
    publish(folder)
    print(f"Accepted {args.id}. Later audits will list it without recommending the change again.")
    return 0


def cmd_reopen(args: argparse.Namespace, folder: Path) -> int:
    decisions = load(folder / "decisions.json", {})
    if decisions.pop(args.id, None) is None:
        print(f"{args.id} has no saved decision.", file=sys.stderr)
        return 2
    write(folder / "decisions.json", json.dumps(decisions, indent=1))
    publish(folder)
    print(f"Reopened {args.id}.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, handler: Any, text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--root", type=Path, default=Path.cwd())
        sub.set_defaults(handler=handler)
        return sub

    add("prior", cmd_prior, "open findings and decisions for the next audit").add_argument("--dimensions", default="")
    save = add("save", cmd_save, "validate a draft from stdin, then save and render it")
    save.add_argument("--evidence", type=Path, required=True)
    save.add_argument("--open", action="store_true")
    add("history", cmd_history, "list audits and rebuild the index")
    add("compare", cmd_compare, "compare two audits").add_argument("audits", nargs="*")
    accept = add("accept", cmd_accept, "keep a finding as is")
    accept.add_argument("id")
    accept.add_argument("--reason", required=True)
    add("reopen", cmd_reopen, "undo an accept").add_argument("id")
    args = parser.parse_args()
    os.umask(0o077)
    return args.handler(args, workspace_dir(args.root))


if __name__ == "__main__":
    sys.exit(main())
