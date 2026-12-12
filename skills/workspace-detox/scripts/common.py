"""Shared constants, redaction and workspace identity. Standard library only, Python 3.9+."""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any

SCHEMA = 1
DIMENSIONS: dict[str, str] = {
    "prompts": "Instruction hygiene",
    "skills": "Capability hygiene",
    "tokens": "Token efficiency",
    "slop": "AI slop and complexity",
    "workflows": "Workflow efficiency",
    "config": "Configuration and security",
}
# Closed vocabulary: finding identity is dimension + check + subject, so wording can change
# between audits without breaking history. "other-<slug>" is the escape hatch.
CHECKS: dict[str, list[str]] = {
    "prompts": ["stale-reference", "conflict", "duplicate-rule", "historical-clutter",
                "memory-drift", "wrong-source-of-truth", "oversized-launch-file"],
    "skills": ["unused", "overlap", "global-scope", "listing-cost", "broken-capability"],
    "tokens": ["launch-context", "session-growth", "cache-rebuild", "expensive-pattern",
               "redundant-calls", "model-choice"],
    "slop": ["overengineering", "dormant", "doc-bloat", "excess-guardrails",
             "overconditioning", "unproven-infrastructure"],
    "workflows": ["recurring-friction", "repeated-reads", "repeated-failures",
                  "orchestration", "iteration-churn", "full-regeneration"],
    "config": ["install-health", "drift", "broken-integration", "permissions",
               "hooks", "secret-exposure", "safeguard-gap"],
}
LEVELS = ["high", "medium", "low"]

_SECRETS: list[tuple[str, re.Pattern[str]]] = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)")),
    ("API key", re.compile(r"\b(?:sk|pk|rk)[-_](?:[A-Za-z]+[-_])*[A-Za-z0-9_-]{16,}")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("AWS key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("Google key", re.compile(r"\bAIza[A-Za-z0-9_-]{30,}")),
    ("Slack token", re.compile(r"\bxox[abeprs]-[A-Za-z0-9-]{10,}")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")),
    ("bearer token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{16,}=*")),
    ("URL credentials", re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)")),
    ("assigned secret", re.compile(
        r"(?i)(?:api[_-]?key|access[_-]?key|private[_-]?key|token|secret|password|passwd|passphrase|authorization)"
        r"[\w-]*[\"']?\s*[=:]\s*[\"']?"
        r"(?!\$)(?=[^\s\"']*\d)[^\s\"',}]{12,}")),
]
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b")


def find_secrets(text: str) -> list[tuple[int, str]]:
    """Return (line number, kind) for secret-shaped strings. Never returns the value."""
    return sorted({(text.count("\n", 0, m.start()) + 1, kind)
                   for kind, pattern in _SECRETS for m in pattern.finditer(text)})


def scrub(value: Any) -> Any:
    """Recursively remove secrets, email addresses and the home path from strings."""
    if isinstance(value, dict):
        return {scrub(k): scrub(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(v) for v in value]
    if not isinstance(value, str):
        return value
    for kind, pattern in _SECRETS:
        value = pattern.sub(f"[redacted {kind}]", value)
    value = _EMAIL.sub("[email]", value)
    home = str(Path.home())
    if len(home) > 1:
        value = value.replace(home, "~").replace(re.sub(r"[^A-Za-z0-9]", "-", home), "~")
    return value


def program_name(words: list[str]) -> str:
    """Basename of the first real word, skipping NAME=value prefixes that may hold secrets."""
    word = next((w for w in words if not re.match(r"^\w+=", w)), "")
    name = os.path.basename(word)
    return name if re.fullmatch(r"[A-Za-z][\w.-]{0,30}", name) and not find_secrets(name) else "other"


def claude_state_file() -> Path:
    return claude_dir() / ".claude.json" if "CLAUDE_CONFIG_DIR" in os.environ else Path.home() / ".claude.json"


def claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()


def history_home() -> Path:
    return Path(os.environ.get("WORKSPACE_DETOX_HOME") or Path.home() / ".workspace-detox").expanduser()


def workspace_dir(root: Path) -> Path:
    """History folder for a workspace: readable name plus a hash of its resolved path."""
    root = root.expanduser().resolve()
    slug = re.sub(r"[^a-z0-9]+", "-", root.name.lower()).strip("-") or "root"
    return history_home() / f"{slug}-{hashlib.sha1(str(root).encode()).hexdigest()[:8]}"


def within(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def estimate_tokens(chars: int) -> int:
    """Rough size only (about 4 characters per token)."""
    return round(chars / 4)


def normalize_subject(subject: str, root: Path) -> str:
    """Make a subject stable: workspace-relative path, no line number or trailing slash."""
    subject = re.sub(r":\d+(?:-\d+)?$", "", subject.strip())
    if subject.startswith(("/", "~")):
        path = Path(os.path.normpath(Path(subject).expanduser()))
        for base in (root, root.resolve()):
            if within(path, base):
                return path.relative_to(base).as_posix()
        return scrub(str(path))
    return re.sub(r"^\./", "", subject).rstrip("/") or "."


def finding_id(dimension: str, check: str, subject: str, root: Path) -> str:
    digest = hashlib.sha1(normalize_subject(subject, root).encode()).hexdigest()[:8]
    return f"{dimension}.{check}.{digest}"
