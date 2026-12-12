from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

import collect
import inventory
import tokens
from common import scrub
from conftest import SECRET, response, tool


def test_one_response_on_many_lines_is_counted_once(setup):
    setup.transcript("s1.jsonl", [response("m1"), response("m1"), response("m1", usage={"output_tokens": 140}), response("m2")])
    result = tokens.analyze(setup.root, 14)
    assert result["totals"]["requests"] == 2
    assert result["totals"]["output"] == 240
    assert result["data_quality"] == {"unparsable_lines": 1, "repeated_response_lines": 2}


def test_resumed_copy_and_symlinked_project_are_not_double_counted(setup):
    setup.transcript("s1.jsonl", [response("m1")])
    setup.transcript("s2.jsonl", [response("m1"), response("m2")])
    os.symlink(setup.config / "projects" / "-work", setup.config / "projects" / "-old-work")
    assert tokens.analyze(setup.root, 14)["totals"]["requests"] == 2


def test_window_workspace_and_current_session_are_respected(setup, tmp_path):
    setup.transcript("s1.jsonl", [response("old", ago_hours=24 * 20), response("new")])
    setup.transcript("s2.jsonl", [response("other")], cwd=tmp_path / "elsewhere", project="-elsewhere")
    setup.transcript("me.jsonl", [response("audit")])
    result = tokens.analyze(setup.root, 14, exclude="me")
    assert result["totals"]["requests"] == 1
    assert result["top_sessions"][0]["start_context"] is None  # it began before the window


def test_price_uses_the_model_specific_cache_multiplier():
    usage = {"input": 88, "write_5m": 0, "write_1h": 216_670, "read": 7_417_629, "output": 56_843}
    assert sum(tokens.price("claude-sonnet-5-5", usage).values()) == pytest.approx(2.1770489)
    assert tokens.price("someone-elses-model", usage) is None


def test_tool_patterns_subagents_and_cache_rebuild(setup):
    big = {"cache_read_input_tokens": 90_000}
    cold = {"cache_read_input_tokens": 0, "cache_creation_input_tokens": 95_000, "cache_creation": {}}
    f = str(setup.root / "docs" / "map.md")
    setup.transcript("s1.jsonl", [
        response("m1", 5, usage=big, content=[tool("a", "Read", file_path=f)]),
        response("m2", 4, usage=big, content=[tool("b", "Read", file_path=f)]),
        response("m3", 3, usage=cold, content=[tool("c", "Edit", file_path=f), tool("d", "Read", file_path=f)]),
        {"type": "user", "timestamp": response("x")["timestamp"],
         "message": {"content": [{"type": "tool_result", "tool_use_id": "b", "is_error": True, "content": "12345"}]}}])
    setup.transcript("s1/subagents/agent-1.jsonl", [response("m4", isSidechain=True)])
    result = tokens.analyze(setup.root, 14)
    assert result["repeat_reads"] == [{"path": "docs/map.md", "count": 1}]  # the read after the edit is legitimate
    assert result["cache_rebuilds"]["count"] == 1
    assert {r["thread"]: r["requests"] for r in result["by_thread"]} == {"main": 3, "subagents": 1}
    assert next(t for t in result["tools"] if t["tool"] == "Read")["errors"] == 1
    assert result["sessions"] == 1


def test_path_scope_follows_file_activity(setup):
    setup.transcript("s1.jsonl", [response("m1", content=[tool("a", "Read", file_path=str(setup.root / "docs/map.md"))])])
    setup.transcript("s2.jsonl", [response("m2", content=[tool("b", "Read", file_path=str(setup.root / "src/x.py"))])])
    assert tokens.analyze(setup.root, 14, [setup.root / "docs"])["totals"]["requests"] == 1


def test_inventory_separates_launch_files_and_reports_leads(setup):
    found = inventory.build(setup.root)
    assert {r["file"]: r["loads"] for r in found["instructions"]} == {"CLAUDE.md": "launch", "AGENTS.md": "launch (imported)"}
    assert [m["ref"] for m in found["missing_imports"]] == ["@docs/gone.md"]
    assert [m["ref"] for m in found["missing_path_leads"]] == ["docs/nowhere.md"]
    (setup.root / "CLAUDE.md").unlink()
    assert inventory.build(setup.root)["instructions"][0]["loads"] == "launch"  # native AGENTS.md fallback


def test_secrets_are_located_but_never_emitted(setup, capsys):
    (setup.config / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(*)", f"Bash(curl -H {SECRET})"]}}))
    (setup.root / ".mcp.json").write_text(json.dumps({"mcpServers": {"x": {"command": "x", "env": {"API_KEY": SECRET}}}}))
    setup.transcript("s1.jsonl", [response("m1", content=[tool("a", "Bash", command=f"deploy {SECRET}"), {"type": "text", "text": "private words"}])])
    result = setup.collect(capsys, "--no-diagnostics")
    stored = (Path(result["evidence_dir"]) / "evidence.json").read_text()
    for text in (json.dumps(result), stored):
        assert SECRET not in text and "private words" not in text
    assert result["config"]["mcp_servers"][0]["literal_credentials_in"] == ["API_KEY"]
    assert result["config"]["permissions"][0]["broad_allow"] == ["Bash(*)"]
    assert {s["file"] for s in result["config"]["secret_shaped_strings"]} == {"~/.claude/settings.json", ".mcp.json"}


def test_scrub_keeps_ordinary_text():
    plain = "token: estimated from tokens: 1200, see skills/sk-notes and task-123"
    assert scrub(plain) == plain
    assert scrub({"a": [f"key {SECRET}", "me@example.com"]}) == {"a": ["key [redacted API key]", "[email]"]}


@pytest.mark.parametrize("args,expected", [
    ([], {"mode": "quick", "days": 14, "save": True, "paths": []}),
    (["--mode", "deep"], {"mode": "deep", "days": 30}),
    (["--dimensions", "tokens,prompts", "--since", "6w"], {"dimensions": ["prompts", "tokens"], "days": 42}),
    (["--path", "docs", "--path", "docs", "--no-save"], {"paths": ["docs"], "save": False}),
])
def test_plan_resolution(setup, capsys, args, expected):
    plan = setup.collect(capsys, "--dry-run", *args)
    assert {k: plan[k] for k in expected} == expected


@pytest.mark.parametrize("args", [["--dimensions", "vibes"], ["--since", "soon"], ["--since", "0d"], ["--path", "/"], ["--path", "missing"]])
def test_bad_arguments_are_rejected(setup, args, capsys):
    sys.argv = ["collect.py", "--root", str(setup.root), *args]
    with pytest.raises(SystemExit) as stopped:
        collect.main()
    assert stopped.value.code == 2


FAKE_CLAUDE = """#!/bin/sh
case "$*" in
 --version) echo "2.1.200 (Claude Code)";;
 doctor) echo "No issues";;
 *"/context"*) printf '%s' '{"num_turns":0,"result":"### Estimated usage by category\\n| Skills | 10k | 2% |\\n| MCP tools (deferred) | 1.5m | 9% |\\n| Free space | 300k | 80% |\\n"}';;
 *) exit 1;;
esac
"""


def test_diagnostics_report_what_actually_ran(setup, capsys, monkeypatch, tmp_path):
    binary = tmp_path / "bin" / "claude"
    binary.parent.mkdir()
    binary.write_text(FAKE_CLAUDE)
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binary.parent}:/usr/bin:/bin")
    assert {d["status"] for d in setup.collect(capsys)["diagnostics"]} == {"skipped"}  # not trusted yet
    (setup.home / ".claude.json").write_text(json.dumps({"projects": {str(setup.root.resolve()): {"hasTrustDialogAccepted": True}}}))
    result = setup.collect(capsys)
    assert {d["name"]: d["status"] for d in result["diagnostics"]} == {
        "claude doctor": "run", "/context": "run", "/skill-doctor": "unavailable", "/usage": "failed"}
    assert result["standing_context"]["total"] == 10_000 and result["standing_context"]["deferred"] == 1_500_000
    monkeypatch.setenv("PATH", "/nonexistent")
    assert {d["status"] for d in setup.collect(capsys)["diagnostics"]} == {"unavailable"}


def fingerprint(base: Path) -> dict[str, str]:
    return {str(p.relative_to(base)): hashlib.sha1(p.read_bytes()).hexdigest() for p in base.rglob("*") if p.is_file()}


def test_audit_changes_nothing_in_workspace_or_config(setup, capsys, monkeypatch):
    from conftest import draft, finding
    setup.transcript("s1.jsonl", [response("m1")])
    before = fingerprint(setup.home)
    saved, _ = setup.save(capsys, monkeypatch, draft(finding()), "--dimensions", "prompts")
    assert Path(saved["report"]).exists()
    assert fingerprint(setup.home) == before


@pytest.mark.parametrize("command,program", [
    ("API_KEY=hunter2hunter /usr/bin/lint --fix", "lint"), ("KEY='two words' run.sh", "run.sh"),
    ("hunter2=only", "other"), (f"{SECRET} x", "other"), ("broken 'quote", "other")])
def test_hook_programs_never_expose_inline_values(setup, capsys, command, program):
    hooks = {"Stop": [{"hooks": [{"type": "command", "command": command}]}]}
    (setup.config / "settings.json").write_text(json.dumps({"hooks": hooks}))
    result = setup.collect(capsys, "--no-diagnostics")
    stored = (Path(result["evidence_dir"]) / "evidence.json").read_text()
    assert result["config"]["hooks"][0]["program"] == program
    assert "hunter2" not in stored and SECRET not in stored
    assert json.loads(stored)["plan"]["root"] == str(setup.root.resolve())


def test_scrub_redacts_suffixed_secret_names():
    assert "abcd1234efgh5678" not in scrub("AWS_SECRET_ACCESS_KEY=abcd1234efgh5678ijkl")
    assert "abcdef123456789" not in scrub("SECRET_KEY: abcdef123456789xyz")


def test_program_is_quote_aware():
    from tokens import _program
    assert _program('echo "a && b" ; pytest -q') == "pytest"
    assert _program('echo "unterminated') == "other"
