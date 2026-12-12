"""Gather audit evidence in one pass: free native diagnostics, config inventory, token usage.

Prints a compact digest and writes full evidence to a private temporary folder. Changes nothing
in the workspace.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

import inventory
import tokens
from common import DIMENSIONS, claude_state_file, scrub, workspace_dir, within

DEFAULT_DAYS = {"quick": 14, "deep": 30}
# (name, argv tail, minimum version, dimensions that use it). Each was observed to finish with
# zero model turns in headless mode; any that ever reports a turn is flagged in the digest.
NATIVE = [
    ("claude doctor", ["doctor"], (0,), {"config"}),
    ("/context", ["-p", "/context"], (0,), {"prompts", "skills", "tokens", "slop"}),
    ("/skill-doctor", ["-p", "/skill-doctor"], (2, 1, 252), {"skills", "slop"}),
    ("/usage", ["-p", "/usage"], (0,), {"tokens", "workflows"}),
]


def positive_days(text: str) -> int:
    match = re.fullmatch(r"(\d+)\s*([dwm]?)", text.strip().lower())
    days = int(match.group(1)) * {"": 1, "d": 1, "w": 7, "m": 30}[match.group(2)] if match else 0
    if not 1 <= days <= 3650:
        raise argparse.ArgumentTypeError(f"use a lookback such as 14d, 6w or 3m, not {text!r}")
    return days


def dimension_list(text: str) -> list[str]:
    chosen = [d.strip() for d in text.split(",") if d.strip()]
    unknown = [d for d in chosen if d not in DIMENSIONS]
    if unknown or not chosen:
        raise argparse.ArgumentTypeError(f"unknown dimension {unknown}; choose from {', '.join(DIMENSIONS)}")
    return [d for d in DIMENSIONS if d in chosen]


def is_trusted(root: Path) -> bool:
    """Whether the user accepted Claude Code's trust prompt for this folder or one above it.

    Headless mode skips that prompt, so without this check auditing an unfamiliar folder could run
    the hooks and MCP servers defined inside it.
    """
    projects = inventory.load_json(claude_state_file()).get("projects")
    return isinstance(projects, dict) and any(
        isinstance(projects.get(str(p)), dict) and projects[str(p)].get("hasTrustDialogAccepted") is True
        for p in (root, *root.parents))


def run_native(root: Path, dimensions: list[str], out: Path) -> list[dict[str, Any]]:
    binary = shutil.which("claude")
    wanted = [n for n in NATIVE if n[3] & set(dimensions)]
    if not is_trusted(root):
        return [{"name": n[0], "status": "skipped", "note": "folder not trusted in Claude Code yet, so its hooks and servers were not started"} for n in wanted]
    if not binary:
        return [{"name": n[0], "status": "unavailable", "note": "claude is not on PATH"} for n in wanted]
    raw = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30).stdout
    version = tuple(int(p) for p in re.findall(r"\d+", raw)[:3]) or (0,)
    results = []
    for name, args, minimum, _ in wanted:
        if version < minimum:
            results.append({"name": name, "status": "unavailable",
                            "note": f"needs Claude Code {'.'.join(map(str, minimum))} or later"})
            continue
        headless = args[0] == "-p"
        argv = [binary, *args, *(["--no-session-persistence", "--output-format", "json"] if headless else [])]
        try:
            done = subprocess.run(argv, cwd=root, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            text, note = done.stdout, ""
            failed = done.returncode != 0
            if headless:
                data = json.loads(text)
                data = data[-1] if isinstance(data, list) else data
                text, failed = str(data.get("result") or ""), failed or bool(data.get("is_error"))
                if data.get("num_turns"):
                    note = "used the model on this version, so it was not free"
        except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError) as error:
            results.append({"name": name, "status": "failed", "note": type(error).__name__})
            continue
        if failed or not text.strip():
            results.append({"name": name, "status": "failed", "note": "returned an error or no output"})
            continue
        (out / (re.sub(r"\W+", "-", name).strip("-") + ".md")).write_text(scrub(text), encoding="utf-8")
        results.append({"name": name, "status": "run", "note": note})
    return results


def parse_context(text: str) -> Optional[dict[str, Any]]:
    """Standing context by category from /context. Deferred tools and free space are not loaded."""
    section = text.split("### Estimated usage by category")[-1].split("###")[0]
    rows = re.findall(r"^\|\s*([^|]+?)\s*\|\s*([\d.,]+)([kmKM]?)\s*\|", section, re.M)
    scale = {"": 1, "k": 1_000, "m": 1_000_000}
    sizes = {name: round(float(number.replace(",", "")) * scale[unit.lower()]) for name, number, unit in rows}
    loaded = {n: v for n, v in sizes.items() if not re.search(r"deferred|free space|buffer|messages", n, re.I)}
    servers: dict[str, list[int]] = {}
    for server, number, unit in re.findall(r"^\|\s*mcp__[^|]+\|\s*([^|]+?)\s*\|\s*([\d.,]+)([kmKM]?)\s*\|", text, re.M):
        row = servers.setdefault(server, [0, 0])
        row[0] += 1
        row[1] += round(float(number.replace(",", "")) * scale[unit.lower()])
    return {"categories": loaded, "total": sum(loaded.values()), "mcp_servers_tools_and_tokens": servers,
            "deferred": sum(v for n, v in sizes.items() if "deferred" in n.lower())} if loaded else None


def digest(evidence: dict[str, Any], dimensions: list[str], deep: bool) -> dict[str, Any]:
    """The part worth putting in front of the model. Everything else stays on disk."""
    top, found = (12 if deep else 6), evidence["inventory"]
    out: dict[str, Any] = {"diagnostics": evidence["diagnostics"], "standing_context": evidence["context"],
                           "launch_est_tokens": found["launch_est_tokens"]}
    if {"prompts", "slop"} & set(dimensions):
        out["prompts"] = {k: found[k][:top] if isinstance(found[k], list) else found[k] for k in (
            "instructions", "recently_changed", "missing_imports", "missing_path_leads", "duplicate_paragraphs", "auto_memory")}
        out["prompts"]["counts"] = {k: len(found[k]) for k in ("instructions", "missing_path_leads", "duplicate_paragraphs")}
    if {"skills", "slop"} & set(dimensions):
        ranked = sorted(found["skills"], key=lambda s: -s.get("listing_est_tokens", 0))
        out["skills"] = {"count": len(ranked), "largest_listings": [[s["name"], s["scope"], s.get("listing_est_tokens")] for s in ranked[:top]],
                         "broken_links": [s["name"] for s in ranked if s.get("broken_link")],
                         "duplicate_names": found["duplicate_skill_names"], "agents": len(found["agents"]),
                         "commands": len(found["commands"]), "plugins": found["plugins"]}
    if "config" in dimensions:
        out["config"] = {k: found[k] for k in ("hooks", "mcp_servers", "permissions", "invalid_settings",
                                               "secret_shaped_strings", "transcript_retention_days")}
    if evidence["tokens"]:
        usage = evidence["tokens"]
        keep = ["window_days", "since", "oldest_transcript", "sessions", "active_days", "usd_by_kind", "usd_per_active_day",
                "median_start_context", "median_peak_context", "cache_rebuilds", "compactions", "repeat_reads_total",
                "repeat_image_views_total", "repeated_identical_commands", "unpriced_requests"]
        out["usage"] = {k: usage[k] for k in keep}
        out["usage"]["totals"] = usage["totals"]
        for key in ("by_model", "by_thread", "by_area", "by_active_skill", "top_sessions", "tools", "repeat_reads", "repeated_full_writes"):
            out["usage"][key] = [{k: v for k, v in row.items() if k not in tokens.KINDS} for row in usage[key][:top]]
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=DEFAULT_DAYS, default="quick")
    parser.add_argument("--dimensions", type=dimension_list, default=list(DIMENSIONS))
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--path", type=Path, action="append", default=[], help="limit scope; repeatable")
    parser.add_argument("--since", type=positive_days, help="lookback such as 30d, 6w, 3m")
    parser.add_argument("--exclude-session", default="", help="session ID to leave out, normally the audit itself")
    parser.add_argument("--no-diagnostics", action="store_true", help="do not start claude subprocesses")
    parser.add_argument("--no-save", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="print the resolved plan and stop")
    args = parser.parse_args()
    os.umask(0o077)
    root = args.root.expanduser().resolve()
    paths = [(p.expanduser() if p.expanduser().is_absolute() else root / p).resolve() for p in args.path]
    for path in [root, *paths]:
        if not path.is_dir():
            parser.error(f"not a folder: {path}")
        if not within(path, root):
            parser.error(f"--path must be inside the workspace root {root}")
    days = args.since or DEFAULT_DAYS[args.mode]
    plan = {"mode": args.mode, "dimensions": args.dimensions, "root": str(root), "days": days, "save": not args.no_save,
            "paths": sorted({p.relative_to(root).as_posix() for p in paths} - {"."})}
    if args.dry_run:
        print(json.dumps({"dry_run": True, **scrub(plan), "history": scrub(str(workspace_dir(root)))}, indent=1))
        return 0
    out = Path(tempfile.mkdtemp(prefix="workspace-detox-"))
    native = [] if args.no_diagnostics else run_native(root, args.dimensions, out)
    if args.no_diagnostics:
        native = [{"name": n[0], "status": "skipped", "note": "--no-diagnostics"} for n in NATIVE if n[3] & set(args.dimensions)]
    context_file = out / "context.md"
    evidence = {
        "plan": plan, "diagnostics": native,
        "context": parse_context(context_file.read_text(encoding="utf-8")) if context_file.exists() else None,
        "inventory": inventory.build(root, paths, days),
        "tokens": tokens.analyze(root, days, paths, args.exclude_session)
        if {"tokens", "workflows", "skills"} & set(args.dimensions) else None,
    }
    (out / "evidence.json").write_text(json.dumps({**scrub(evidence), "plan": plan}), encoding="utf-8")
    print(json.dumps({"plan": scrub(plan), "evidence_dir": str(out), "evidence_files": sorted(p.name for p in out.iterdir()),
                      **scrub(digest(evidence, args.dimensions, args.mode == "deep"))}, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
