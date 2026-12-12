"""Synthetic Claude Code setup. Nothing here reads the real home folder or calls a model."""
from __future__ import annotations

import io
import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect  # noqa: E402
import store  # noqa: E402

SECRET = "sk-ant-" + "a1b2c3d4" * 4
NOW = datetime.now(timezone.utc)


def response(mid, ago_hours=1, model="claude-opus-5-5", usage=None, content=None, **extra):
    """One transcript line of an assistant response."""
    usage = {"input_tokens": 10, "output_tokens": 100, "cache_read_input_tokens": 1000,
             "cache_creation_input_tokens": 50, "cache_creation": {"ephemeral_1h_input_tokens": 50}, **(usage or {})}
    return {"type": "assistant", "timestamp": (NOW - timedelta(hours=ago_hours)).isoformat(),
            "message": {"id": mid, "model": model, "usage": usage, "content": content or []}, **extra}


def tool(call_id, name, **args):
    return {"type": "tool_use", "id": call_id, "name": name, "input": args}


class Setup:
    def __init__(self, base: Path) -> None:
        self.home, self.root, self.config = base / "home", base / "home" / "work", base / "home" / ".claude"
        for folder in (self.root / "docs", self.config / "projects"):
            folder.mkdir(parents=True)

    def transcript(self, name, rows, cwd=None, project="-work"):
        path = self.config / "projects" / project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps({"cwd": str(cwd or self.root), **r}) for r in rows) + "\nnot json \"usage\"\n")
        return path

    def collect(self, capsys, *args):
        sys.argv = ["collect.py", "--root", str(self.root), *args]
        assert collect.main() == 0
        return json.loads(capsys.readouterr().out)

    def save(self, capsys, monkeypatch, draft, *args):
        result = self.collect(capsys, "--no-diagnostics", *args)
        monkeypatch.setattr(sys, "stdin", io.StringIO(as_text(draft)))
        code, out, err = self.store(capsys, "save", "--evidence", result["evidence_dir"])
        return (json.loads(out) if code == 0 else None), err

    def store(self, capsys, command, *args):
        sys.argv = ["store.py", command, "--root", str(self.root), *args]
        code = store.main()
        captured = capsys.readouterr()
        return code, captured.out, captured.err


@pytest.fixture
def setup(tmp_path, monkeypatch):
    made = Setup(tmp_path)
    monkeypatch.setenv("HOME", str(made.home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    monkeypatch.setenv("WORKSPACE_DETOX_HOME", str(tmp_path / "history"))
    (made.root / "CLAUDE.md").write_text("# Work\n\n@AGENTS.md\n\nMissing: @docs/gone.md\n")
    (made.root / "AGENTS.md").write_text("Use `docs/nowhere.md`. See [map](docs/map.md).\n")
    (made.root / "docs" / "map.md").write_text("map")
    return made


def as_text(draft):
    """Write a draft in the line format the skill sends."""
    labels = {v: k for k, v in store.FINDING_FIELDS.items()}
    lines = [f"summary: {draft['summary']}", *(f"{k}: {v}" for k, v in draft.get("extra", {}).items())]
    lines += [f"coverage {d}: {c['status']} | {c['note']}" for d, c in draft["coverage"].items()]
    lines += [f"resolved {r['id']}: {r['evidence']}" for r in draft.get("resolved", [])]
    lines += [f"question: {q}" for q in draft.get("open_questions", [])]
    lines += [f"limitation: {q}" for q in draft.get("limitations", [])]
    for item in draft["findings"]:
        lines += ["", f"finding: {item['dimension']}/{item['check']} | {item['subject']}"]
        lines += [f"{labels[k]}: {v}" for k, v in item.items() if k in labels]
        lines += [f"evidence: {x['source']} | {x['detail']}" for x in item["evidence"]]
    return "\n".join(lines)


def finding(**changes):
    return {"dimension": "prompts", "check": "stale-reference", "subject": "AGENTS.md", "title": "Dead path in AGENTS.md",
            "impact": "medium", "confidence": "high", "basis": "demonstrated",
            "evidence": [{"source": "AGENTS.md:1", "detail": "docs/nowhere.md does not exist"}],
            "impact_note": "Wasted lookups.", "recommendation": "Remove the line.", "trade_off": "None.", **changes}


def draft(*findings, dims=("prompts",), **extra):
    return {"summary": "One thing to fix.", "findings": list(findings),
            "coverage": {d: {"status": "assessed", "note": "All files."} for d in dims}, **extra}
