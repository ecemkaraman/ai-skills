"""Read-only inventory of Claude Code configuration: sizes, names and leads to verify.

Settings and MCP files are reduced to names and shapes. Values of env vars, headers, URLs and
command arguments are never emitted.
"""
from __future__ import annotations

import json
import os
import re
import shlex
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Optional

from common import claude_dir, claude_state_file, estimate_tokens, find_secrets, program_name, scrub, within

SKIP = {"node_modules", ".git", ".venv", "venv", "__pycache__", "dist", "build", ".next", "vendor",
        "target", ".trash", "site-packages", ".cache", "worktrees"}
MEMORY_NAMES = {"CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"}
MAX_DIRS = 20_000
_IMPORT = re.compile(r"(?<![\w`@/])@((?:~/|\.{1,2}/|/)?[\w][\w./ -]*?\.\w{1,8}|~/[\w./-]+)(?=[\s),;:]|\.\s|\.?$)", re.M)
_LINK = re.compile(r"\]\((?!https?:|mailto:|#)([^)\s#]+)")
_CODE_PATH = re.compile(r"`((?:~/|\.{1,2}/|[\w.-]+/)[\w./-]*\.[A-Za-z]\w{0,5})`")


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(read(path) or "{}")
    except json.JSONDecodeError:
        return {"__invalid__": True}
    return data if isinstance(data, dict) else {}


def frontmatter(text: str) -> dict[str, str]:
    """Top-level keys with folded values. Enough for skills and agents without a YAML library."""
    match = re.match(r"---\s*\n(.*?)\n---\s*(?:\n|$)", text, re.S)
    fields: dict[str, str] = {}
    key = None
    for line in match.group(1).splitlines() if match else []:
        top = re.match(r"([A-Za-z_][\w-]*):\s*(.*)", line)
        if top:
            key, value = top.group(1), top.group(2)
            fields[key] = "" if value in {">", ">-", "|", "|-"} else value.strip("\"'")
        elif key and line.strip():
            fields[key] = f"{fields[key]} {line.strip()}".strip()
    return fields


def _walk(bases: Iterable[Path]) -> tuple[list[Path], list[Path], bool]:
    """Find memory files and .claude folders, skipping dependencies and build output."""
    memory, configs, visited = [], [], 0
    for base in bases:
        for folder, names, files in os.walk(base):
            visited += 1
            if visited > MAX_DIRS:
                return memory, configs, True
            here = Path(folder)
            if ".claude" in names:
                configs.append(here / ".claude")
            names[:] = [n for n in names if n not in SKIP and n != ".claude"]
            memory += [here / f for f in files if f in MEMORY_NAMES]
    return memory, configs, False


def _imports(path: Path, hops: int = 4) -> tuple[list[Path], list[tuple[int, str]]]:
    """Follow @imports (documented limit: four hops). Returns files found and missing targets."""
    found: list[Path] = []
    missing: list[tuple[int, str]] = []
    text = re.sub(r"```.*?```|`[^`\n]*`", lambda m: re.sub(r"[^\n]", " ", m.group()), read(path), flags=re.S)
    for match in _IMPORT.finditer(text):
        target = Path(match.group(1)).expanduser()
        target = target if target.is_absolute() else path.parent / target
        if target.is_file():
            found.append(target)
            if hops > 1:
                found += _imports(target, hops - 1)[0]
        elif match.group(1).endswith(".md"):
            missing.append((text.count("\n", 0, match.start()) + 1, "@" + match.group(1)))
    return found, missing


def _missing_paths(path: Path, root: Path) -> list[tuple[int, str]]:
    """Referenced paths that resolve nowhere. Leads only: examples and planned files also match."""
    text, out = read(path), []
    for pattern in (_LINK, _CODE_PATH):
        for match in pattern.finditer(text):
            ref = match.group(1)
            if re.search(r"[<>*{}$]|\.\.\.|YYYY|path/to|example", ref):
                continue
            target = Path(ref).expanduser()
            bases = [Path("/")] if target.is_absolute() else [path.parent, path.resolve().parent, root]
            if not any((base / target).exists() for base in bases):
                out.append((text.count("\n", 0, match.start()) + 1, ref))
    return sorted(set(out))


def _memory_tokens(text: str) -> int:
    """MEMORY.md loads its first 200 lines or 25 KB, whichever comes first."""
    return estimate_tokens(len("\n".join(text.splitlines()[:200]).encode()[:25_000]))


def _hooks(source: str, settings: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    hooks = settings.get("hooks")
    for event, groups in hooks.items() if isinstance(hooks, dict) else []:
        for group in groups if isinstance(groups, list) else []:
            for hook in group.get("hooks", []) if isinstance(group, dict) else []:
                command = str(hook.get("command", ""))
                try:
                    words = shlex.split(command)
                except ValueError:
                    words = []  # unbalanced quotes: report "other" rather than guess
                scripts = [Path(os.path.expandvars(w.strip("\"'"))).expanduser() for w in words
                           if re.search(r"\.(?:sh|py|js|mjs|ts)[\"']?$", w)]
                rows.append({"event": event, "matcher": group.get("matcher", ""), "type": hook.get("type"),
                             "program": program_name(words) if command else None,
                             "missing_script": any(s.is_absolute() and not s.exists() for s in scripts),
                             "source": source})
    return rows


def _broad(rule: str) -> bool:
    return bool(re.fullmatch(r"(?:Bash|Write|Edit|WebFetch|\*)(?:\(\s*\**:?\**\s*\))?", rule) or
                re.match(r"Bash\((?:sudo|rm|curl|sh|bash|zsh|python3?|node|eval)\b\s*:?\*?\s*\*?\)$", rule))


def build(root: Path, paths: Optional[list[Path]] = None, days: int = 14) -> dict[str, Any]:
    root, user = root.resolve(), claude_dir()
    bases = [p.resolve() for p in paths or []] or [root]
    nested, configs, truncated = _walk(bases)
    ancestors = [root, *root.parents]

    def label(path: Path) -> str:
        return path.relative_to(root).as_posix() if within(path, root) else scrub(str(path))

    launch: dict[Path, str] = {}
    chain = [a / n for a in ancestors for n in ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md")]
    if not any(p.is_file() for p in chain):  # AGENTS.md is only read natively without a CLAUDE.md
        chain += [a / "AGENTS.md" for a in ancestors]
    chain.append(user / "CLAUDE.md")
    rules = [r for base in (user, root / ".claude") for r in sorted((base / "rules").rglob("*.md"))]
    chain += [r for r in rules if "paths" not in frontmatter(read(r))]
    missing_imports = []
    for path in chain:
        if path.is_file() and path not in launch:
            launch[path] = "launch"
            found, missing = _imports(path)
            missing_imports += [{"file": label(path), "line": n, "ref": ref} for n, ref in missing]
            for item in found:
                launch.setdefault(item, "launch (imported)")
    on_demand = {p: "on demand" if p.name != "AGENTS.md" else "only if imported or read"
                 for p in nested if p not in launch and p.resolve() not in {q.resolve() for q in launch}}
    on_demand.update({r: "on demand (path rule)" for r in rules if r not in launch})

    instructions, secrets, leads = [], [], []
    paragraphs: dict[str, set[str]] = defaultdict(set)
    counted: set[Path] = set()
    for path, loads in {**launch, **on_demand}.items():
        if path.resolve() in counted:
            continue
        counted.add(path.resolve())
        text = read(path)
        instructions.append({"file": label(path), "loads": loads, "lines": len(text.splitlines()),
                             "est_tokens": estimate_tokens(len(text)),
                             "modified": datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()})
        secrets += [{"file": label(path), "line": n, "kind": kind} for n, kind in find_secrets(text)]
        leads += [{"file": label(path), "line": n, "ref": ref} for n, ref in _missing_paths(path, root)]
        for block in re.split(r"\n\s*\n|\n(?=[-*] )", text):
            block = re.sub(r"\s+", " ", block).strip()
            if len(block) >= 120:
                paragraphs[block].add(label(path))
    duplicates = [{"files": sorted(files), "starts": scrub(block[:80]), "est_tokens": estimate_tokens(len(block))}
                  for block, files in paragraphs.items() if len(files) > 1]

    memory_dir = user / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(root)) / "memory"
    index = read(memory_dir / "MEMORY.md")
    linked = {Path(ref).name for ref in _LINK.findall(index)}
    present = {p.name for p in memory_dir.glob("*.md")} - {"MEMORY.md"}
    memory = {"index_lines": len(index.splitlines()), "est_tokens_loaded": _memory_tokens(index),
              "files": len(present), "dangling_links": sorted(linked - present)[:20],
              "unindexed_files": sorted(present - linked)[:20]}

    skills, agents, commands = [], [], []
    for scope, base in [("user", user)] + [("project" if c.parent == root else label(c.parent), c) for c in configs]:
        for entry in sorted((base / "skills").glob("*")) if (base / "skills").is_dir() else []:
            if entry.is_symlink() and not entry.exists():
                skills.append({"name": entry.name, "scope": scope, "broken_link": True})
            elif (entry / "SKILL.md").is_file():
                text = read(entry / "SKILL.md")
                meta = frontmatter(text)
                manual = meta.get("disable-model-invocation", "").lower() == "true"
                listing = len(meta.get("description", "")) + len(meta.get("when_to_use", ""))
                skills.append({"name": meta.get("name") or entry.name, "scope": scope, "manual_only": manual,
                               "listing_est_tokens": 0 if manual else estimate_tokens(min(listing, 1536)),
                               "body_lines": len(text.splitlines())})
                secrets += [{"file": f"{scope} skill {entry.name}", "line": n, "kind": kind}
                            for n, kind in find_secrets(text)]
        agents += [{"name": p.stem, "scope": scope} for p in sorted((base / "agents").glob("*.md"))]
        commands += [{"name": p.stem, "scope": scope} for p in sorted((base / "commands").rglob("*.md"))]

    hooks, servers, permissions, invalid, plugins = [], [], [], [], {}
    state = load_json(claude_state_file())
    sources = [(label(p), load_json(p)) for c in [user, *configs]
               for p in (c / "settings.json", c / "settings.local.json") if p.is_file()]
    retention = None
    for source, data in sources:
        if data.get("__invalid__"):
            invalid.append(source)
        hooks += _hooks(source, data)
        plugins.update(data.get("enabledPlugins") or {})
        retention = data.get("cleanupPeriodDays", retention)
        rules_found = data.get("permissions") or {}
        if rules_found:
            permissions.append({
                "source": source, "mode": rules_found.get("defaultMode"),
                **{kind: len(rules_found.get(kind) or []) for kind in ("allow", "ask", "deny")},
                "broad_allow": [r for r in rules_found.get("allow") or [] if isinstance(r, str) and _broad(r)]})
    mcp_files = [(label(p), load_json(p).get("mcpServers")) for p in [root / ".mcp.json", *(c.parent / ".mcp.json" for c in configs)] if p.is_file()]
    mcp_files += [("user", state.get("mcpServers")),
                  ("local", ((state.get("projects") or {}).get(str(root)) or {}).get("mcpServers"))]
    for source, entries in dict(mcp_files).items():
        for name, server in (entries or {}).items():
            literal = [k for part in ("env", "headers") for k, v in (server.get(part) or {}).items()
                       if isinstance(v, str) and "$" not in v and re.search(r"(?i)key|token|secret|auth|pass", k)]
            servers.append({"name": name, "source": source, "type": server.get("type") or "stdio",
                            "literal_credentials_in": literal})
    for path in [root / ".mcp.json", *(c / f for c in [user, *configs] for f in ("settings.json", "settings.local.json"))]:
        if path.is_file():
            secrets += [{"file": label(path), "line": n, "kind": kind} for n, kind in find_secrets(read(path))]

    recent_cutoff = (datetime.now() - timedelta(days=days)).date().isoformat()
    names = Counter(s["name"] for s in skills)
    launch_rows = [r for r in instructions if r["loads"].startswith("launch")]
    return {
        "instructions": sorted(instructions, key=lambda r: (not r["loads"].startswith("launch"), -r["est_tokens"])),
        "launch_est_tokens": sum(r["est_tokens"] for r in launch_rows) + memory["est_tokens_loaded"],
        "recently_changed": [r["file"] for r in instructions if r["modified"] >= recent_cutoff],
        "missing_imports": missing_imports, "missing_path_leads": leads, "duplicate_paragraphs": duplicates,
        "auto_memory": memory, "skills": skills, "duplicate_skill_names": [n for n, c in names.items() if c > 1],
        "agents": agents, "commands": commands, "plugins": plugins, "hooks": hooks, "mcp_servers": servers,
        "permissions": permissions, "invalid_settings": invalid, "secret_shaped_strings": secrets,
        "transcript_retention_days": retention or 30, "walk_truncated": truncated,
    }
