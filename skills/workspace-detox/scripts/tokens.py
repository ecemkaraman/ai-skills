"""Aggregate token usage and tool behaviour from local Claude Code transcripts.

Emits counts, sizes, tool names and file paths. Never emits prompts, replies or command text.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from common import claude_dir, program_name, within

METHOD = 1  # bump when a change makes results incomparable with earlier audits
PRICES_AS_OF = "2026-12-12"
# (model prefix, input $/M, cache-read multiplier). Checked against the official pricing page.
# Output is 5x input, 5-minute cache writes 1.25x, 1-hour writes 2x for every model listed.
PRICES: list[tuple[str, float, float]] = [
    ("claude-fable-5-2", 8, .025), ("claude-fable-5-1", 10, .025), ("claude-fable-5", 10, .1),
    ("claude-opus-5-5", 4, .05), ("claude-opus-5", 5, .1), ("claude-opus-4-5", 5, .1),
    ("claude-opus-4-6", 5, .1), ("claude-opus-4-7", 5, .1), ("claude-opus-4-8", 5, .1),
    ("claude-sonnet-5-5", 2, .05), ("claude-sonnet-5", 2, .1), ("claude-sonnet-4", 3, .1),
    ("claude-haiku-4-5", 1, .1),
]
KINDS = ["input", "write_5m", "write_1h", "read", "output"]
FILE_TOOLS = {"Read", "Edit", "Write", "NotebookEdit", "MultiEdit"}
IMAGE = re.compile(r"\.(?:png|jpe?g|gif|webp|svg|pdf)$", re.I)
_RELEVANT = ('"usage"', '"tool_use"', '"tool_result"', '"compact_boundary"')


def price(model: str, usage: dict[str, int]) -> Optional[dict[str, float]]:
    """API list-price equivalent in dollars by token kind, or None for an unknown model."""
    if model.startswith("claude-haiku-5-5"):
        long_prompt = usage["input"] + usage["write_5m"] + usage["write_1h"] + usage["read"] > 100_000
        base, read = (.5 if long_prompt else .1), .1
    else:
        match = next(((b, r) for prefix, b, r in PRICES if model.startswith(prefix)), None)
        if match is None:
            return None
        base, read = match
    multipliers = {"input": 1, "write_5m": 1.25, "write_1h": 2, "read": read, "output": 5}
    return {k: usage[k] * base * multipliers[k] / 1e6 for k in KINDS}


def _usage(raw: dict[str, Any]) -> dict[str, int]:
    split = raw.get("cache_creation") or {}
    total = raw.get("cache_creation_input_tokens") or 0
    hour = split.get("ephemeral_1h_input_tokens") or 0
    return {"input": raw.get("input_tokens") or 0, "write_5m": max(total - hour, 0), "write_1h": hour,
            "read": raw.get("cache_read_input_tokens") or 0, "output": raw.get("output_tokens") or 0}


_SKIP_PROGRAMS = {"cd", "export", "set", "source", "mkdir", "echo", "#"}
_OPERATORS = {"&&", "||", ";", "|", "&", "\n"}


def _program(command: str) -> str:
    """Name of the first real program in a shell command, never its arguments."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        return "other"
    words: list[str] = []
    for token in [*tokens, ";"]:
        if token and set(token) <= set("&|;"):
            if words and words[0] not in _SKIP_PROGRAMS:
                return program_name(words)
            words = []
        elif token and not words and re.match(r"^\w+=", token):
            continue
        else:
            words.append(token)
    return "other"


def _rows(path: Path, bad: Counter) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if not any(marker in line for marker in _RELEVANT):
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                bad["unparsable_lines"] += 1
                continue
            if isinstance(row, dict):
                yield row


def _when(row: dict[str, Any]) -> Optional[datetime]:
    try:
        stamp = datetime.fromisoformat(str(row.get("timestamp")).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


class Session:
    def __init__(self, sid: str) -> None:
        self.id = sid
        self.cwd: Optional[Path] = None
        self.requests: dict[str, dict[str, Any]] = {}
        self.began_earlier = False
        self.areas: Counter = Counter()
        self.calls: Counter = Counter()
        self.errors: Counter = Counter()
        self.result_chars: Counter = Counter()
        self.rereads: Counter = Counter()
        self.writes: Counter = Counter()
        self.commands: Counter = Counter()
        self.compactions: list[datetime] = []


def _read_file(path: Path, session: Session, cutoff: datetime, seen: set[str],
               calls_seen: set[str], bad: Counter) -> None:
    names: dict[str, str] = {}
    reads: set[tuple[str, str]] = set()
    for row in _rows(path, bad):
        when = _when(row)
        if when is None:
            continue
        if session.cwd is None and row.get("cwd"):
            session.cwd = Path(row["cwd"])
        sidechain = bool(row.get("isSidechain")) or "subagents" in path.parts
        message = row.get("message") if isinstance(row.get("message"), dict) else {}
        if when < cutoff:
            if message.get("usage") and not sidechain:
                session.began_earlier = True
            continue
        if row.get("subtype") == "compact_boundary":
            session.compactions.append(when)
            reads.clear()
        model = str(message.get("model") or "")
        if row.get("type") == "assistant" and message.get("usage") and not model.startswith("<"):
            # One API response spans several lines, and resumed sessions copy earlier lines.
            key = str(message.get("id") or row.get("requestId") or row.get("uuid"))
            usage = _usage(message["usage"])
            if key in session.requests:
                kept = session.requests[key]["usage"]
                for kind in KINDS:
                    kept[kind] = max(kept[kind], usage[kind])
                bad["repeated_response_lines"] += 1
            elif key in seen:
                bad["repeated_response_lines"] += 1
            else:
                seen.add(key)
                session.requests[key] = {"when": when, "model": model, "usage": usage, "side": sidechain,
                                         "effort": row.get("effort") if isinstance(row.get("effort"), str) else None,
                                         "skill": row.get("attributionSkill") or None}
        for block in message.get("content") if isinstance(message.get("content"), list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                call_id = str(block.get("id"))
                if call_id in names or call_id in calls_seen:
                    continue
                calls_seen.add(call_id)
                name, args = str(block.get("name")), block.get("input") or {}
                names[call_id] = name
                session.calls[name] += 1
                target = args.get("file_path") or args.get("notebook_path")
                if name in FILE_TOOLS and target:
                    session.areas[target] += 1
                    if name == "Read":
                        part = json.dumps([args.get(k) for k in ("offset", "limit", "pages")])
                        if (target, part) in reads:
                            session.rereads[target] += 1
                        reads.add((target, part))
                    else:
                        reads = {r for r in reads if r[0] != target}
                        session.writes[target] += name == "Write"
                elif name == "Bash":
                    command = str(args.get("command", ""))
                    session.commands[(_program(command), hash(command))] += 1
            elif block.get("type") == "tool_result" and str(block.get("tool_use_id")) in names:
                name = names[str(block["tool_use_id"])]
                content = block.get("content")
                session.errors[name] += bool(block.get("is_error"))
                session.result_chars[name] += len(content) if isinstance(content, str) else sum(
                    len(str(c.get("text", ""))) for c in content or [] if isinstance(c, dict))


def _add(bucket: dict[str, Any], request: dict[str, Any]) -> None:
    bucket["requests"] = bucket.get("requests", 0) + 1
    for kind in KINDS:
        bucket[kind] = bucket.get(kind, 0) + request["usage"][kind]
    bucket["usd"] = bucket.get("usd", 0.0) + sum((request["price"] or {}).values())


def _table(groups: dict[str, dict[str, Any]], label: str, limit: int) -> list[dict[str, Any]]:
    rows = sorted(groups.items(), key=lambda item: -item[1]["usd"])
    return [{label: name, **{k: round(v, 4) if k == "usd" else v for k, v in row.items()}}
            for name, row in rows[:limit]]


def _context(request: dict[str, Any]) -> int:
    usage = request["usage"]
    return usage["input"] + usage["write_5m"] + usage["write_1h"] + usage["read"]


def analyze(root: Path, days: int, paths: Optional[list[Path]] = None,
            exclude: str = "", now: Optional[datetime] = None) -> dict[str, Any]:
    root, now = root.resolve(), now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    scope = [p.resolve() for p in paths or []] or [root]
    bad: Counter = Counter()
    seen: set[str] = set()
    calls_seen: set[str] = set()
    visited: set[Path] = set()
    sessions: dict[str, Session] = {}
    projects = claude_dir() / "projects"
    oldest: Optional[float] = None
    for project in sorted(projects.iterdir()) if projects.is_dir() else []:
        real = project.resolve()
        if not real.is_dir() or real in visited:  # a moved workspace may be symlinked
            continue
        visited.add(real)
        for path in sorted(real.rglob("*.jsonl"), key=lambda p: p.stat().st_mtime):
            mtime = path.stat().st_mtime
            oldest = min(oldest or mtime, mtime)
            sid = path.relative_to(real).parts[0].replace(".jsonl", "")
            if mtime < cutoff.timestamp() or (exclude and sid == exclude):
                continue
            _read_file(path, sessions.setdefault(sid, Session(sid)), cutoff, seen, calls_seen, bad)

    def location(target: str) -> Optional[Path]:
        path = Path(os.path.normpath(target))
        for base in (root, session.cwd):
            if base and within(path, base) and within(base, root):
                return path
        return None

    groups: dict[str, dict[str, dict[str, Any]]] = {k: defaultdict(dict) for k in
                                                    ("model", "skill", "area", "day", "thread")}
    totals: dict[str, Any] = {}
    usd_by_kind: Counter = Counter()
    efforts: dict[str, Counter] = defaultdict(Counter)
    unpriced: Counter = Counter()
    calls, errors, chars, rereads, rewrites, repeated = (Counter() for _ in range(6))
    table, rebuilds, rebuild_tokens, compactions = [], 0, 0, 0
    for session in sessions.values():
        if not session.requests or session.cwd is None or not (
                within(session.cwd, root) or within(session.cwd.resolve(), root)):
            continue
        files = Counter()
        for target, count in session.areas.items():
            located = location(target)
            files[located if located else Path("/outside")] += count
        if scope != [root]:
            inside = sum(n for p, n in files.items() if any(within(p, s) for s in scope))
            if not any(within(session.cwd.resolve(), s) for s in scope) and inside * 2 <= sum(files.values()):
                continue
        areas: Counter = Counter()
        for path, count in files.items():
            rel = path.relative_to(root).parts[:-1] if within(path, root) else ("outside workspace",)
            areas["/".join(rel[:2]) or "."] += count
        # Scratch files say nothing about the work area when workspace files were touched too.
        inside_areas = Counter({a: n for a, n in areas.items() if a != "outside workspace"})
        area = (inside_areas or areas or Counter({"no file activity": 1})).most_common(1)[0][0]
        requests = sorted(session.requests.values(), key=lambda r: r["when"])
        own: dict[str, Any] = {}
        previous: Optional[dict[str, Any]] = None
        for request in requests:
            request["price"] = price(request["model"], request["usage"])
            if request["price"] is None:
                unpriced[request["model"] or "unknown"] += 1
            for kind, dollars in (request["price"] or {}).items():
                usd_by_kind[kind] += dollars
            efforts[request["model"]][request["effort"] or "unrecorded"] += 1
            for bucket in (totals, own, groups["model"][request["model"]], groups["area"][area],
                           groups["day"][request["when"].astimezone().date().isoformat()],
                           groups["thread"]["subagents" if request["side"] else "main"],
                           groups["skill"][request["skill"] or "(no skill active)"]):
                _add(bucket, request)
            if request["side"]:
                continue
            if previous:
                before, written = _context(previous), request["usage"]["write_5m"] + request["usage"]["write_1h"]
                compacted = any(previous["when"] <= c <= request["when"] for c in session.compactions)
                if before > 20_000 and written > before * .5 and request["usage"]["read"] < before * .5 and not compacted:
                    rebuilds += 1
                    rebuild_tokens += written
            previous = request
        main = [r for r in requests if not r["side"]]
        compactions += len(session.compactions)
        table.append({"session": session.id[:8], "date": requests[0]["when"].astimezone().date().isoformat(),
                      "area": area, "requests": len(requests), "usd": round(own["usd"], 4),
                      "start_context": _context(main[0]) if main and not session.began_earlier else None,
                      "peak_context": max(map(_context, main)) if main else None,
                      "compactions": len(session.compactions),
                      "skills": sorted({r["skill"] for r in requests if r["skill"]})})
        calls += session.calls
        errors += session.errors
        chars += session.result_chars
        for source, sink in ((session.rereads, rereads), (session.writes, rewrites)):
            for target, count in source.items():
                located = location(target)
                name = located.relative_to(root).as_posix() if located and within(located, root) else target
                if sink is rereads or count > 2:
                    sink[name] += count
        for (program, _), count in session.commands.items():
            if count > 2:
                repeated[program] += count - 1
    table.sort(key=lambda row: -row["usd"])
    starts = [row["start_context"] for row in table if row["start_context"]]
    peaks = [row["peak_context"] for row in table if row["peak_context"]]
    active = len(groups["day"])
    totals["usd"] = round(totals.get("usd", 0.0), 4)
    return {
        "method": METHOD, "window_days": days, "since": cutoff.date().isoformat(), "until": now.date().isoformat(),
        "oldest_transcript": datetime.fromtimestamp(oldest).date().isoformat() if oldest else None,
        "sessions": len(table), "active_days": active, "totals": totals,
        "usd_by_kind": {k: round(usd_by_kind[k], 4) for k in KINDS},
        "usd_per_active_day": round(totals["usd"] / active, 4) if active else None,
        "median_start_context": int(statistics.median(starts)) if starts else None,
        "median_peak_context": int(statistics.median(peaks)) if peaks else None,
        "cache_rebuilds": {"count": rebuilds, "tokens_rewritten": rebuild_tokens}, "compactions": compactions,
        "by_model": [{**row, "effort": dict(efforts[row["model"]])} for row in _table(groups["model"], "model", 10)],
        "by_thread": _table(groups["thread"], "thread", 2),
        "by_area": _table(groups["area"], "area", 12),
        "by_active_skill": _table(groups["skill"], "skill", 15),
        "by_day": sorted(_table(groups["day"], "day", 400), key=lambda row: row["day"]),
        "top_sessions": table[:12],
        "tools": [{"tool": t, "calls": n, "errors": errors[t], "result_chars": chars[t]}
                  for t, n in sorted(calls.items(), key=lambda i: -chars[i[0]])[:15]],
        # Same file and range read again with no Edit/Write between. Bash changes are invisible here,
        # so image rereads usually mean a new render rather than a wasted read.
        "repeat_reads": [{"path": p, "count": n} for p, n in rereads.most_common() if not IMAGE.search(p)][:10],
        "repeat_reads_total": sum(n for p, n in rereads.items() if not IMAGE.search(p)),
        "repeat_image_views": [{"path": p, "count": n} for p, n in rereads.most_common() if IMAGE.search(p)][:5],
        "repeat_image_views_total": sum(n for p, n in rereads.items() if IMAGE.search(p)),
        "repeated_full_writes": [{"path": p, "count": n} for p, n in rewrites.most_common(10)],
        "repeated_identical_commands": [{"program": p, "extra_runs": n} for p, n in repeated.most_common(8)],
        "data_quality": dict(bad), "unpriced_requests": dict(unpriced), "prices_as_of": PRICES_AS_OF,
    }
