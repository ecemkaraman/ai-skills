from __future__ import annotations

import json
import re
import stat
from html.parser import HTMLParser
from pathlib import Path

import pytest

from common import CHECKS, DIMENSIONS, finding_id
from conftest import SECRET, draft, finding, response

ONLY = ("--dimensions", "prompts")
SKILL = Path(__file__).resolve().parents[1]


def test_finding_lifecycle_and_unassessed_is_not_resolved(setup, capsys, monkeypatch):
    run = lambda d, *a: setup.save(capsys, monkeypatch, d, *(a or ONLY))  # noqa: E731
    first, _ = run(draft(finding()))
    identity = first["findings"][0]["id"]
    assert first["new"] == 1
    again, _ = run(draft(finding(title="Reworded title", subject="./AGENTS.md:40")))
    assert again["persistent"] == 1 and again["findings"][0]["id"] == identity
    silent, _ = run(draft())
    assert (silent["resolved"], silent["not_rechecked"]) == (0, 1)
    other, _ = run(draft(dims=("tokens",)), "--dimensions", "tokens")
    assert other["not_rechecked"] == 1
    fixed, _ = run(draft(resolved=[{"id": identity, "evidence": "The line is gone."}]))
    assert (fixed["resolved"], fixed["not_rechecked"]) == (1, 0)
    back, _ = run(draft(finding()))
    assert back["recurring"] == 1


def test_decisions_survive_audits_and_flag_rising_impact(setup, capsys, monkeypatch):
    saved, _ = setup.save(capsys, monkeypatch, draft(finding(impact="low")), *ONLY)
    identity = saved["findings"][0]["id"]
    assert setup.store(capsys, "accept", identity, "--reason", "Deliberate <b>choice</b>")[0] == 0
    prior = json.loads(setup.store(capsys, "prior")[1])
    assert prior["open"] == [] and prior["accepted"][0]["id"] == identity
    later, _ = setup.save(capsys, monkeypatch, draft(finding(impact="high")), *ONLY)
    html = Path(later["report"]).read_text()
    assert later["accepted"] == 1 and later["new"] == 0
    assert "Start with these" not in html and "Impact was low when you accepted it and is high now" in html
    assert "<b>choice" not in html
    assert setup.store(capsys, "reopen", identity)[0] == 0
    assert len(json.loads(setup.store(capsys, "prior")[1])["open"]) == 1
    assert setup.store(capsys, "accept", "nope", "--reason", "x")[0] == 2


def test_no_save_reads_history_but_writes_none(setup, capsys, monkeypatch, tmp_path):
    setup.save(capsys, monkeypatch, draft(finding()), *ONLY)
    before = sorted((tmp_path / "history").rglob("*"))
    result, _ = setup.save(capsys, monkeypatch, draft(finding()), *ONLY, "--no-save")
    assert result["persistent"] == 1 and result["index"] is None and Path(result["report"]).exists()
    assert sorted((tmp_path / "history").rglob("*")) == before


def test_invalid_draft_saves_nothing_and_lists_every_problem(setup, capsys, monkeypatch, tmp_path):
    bad = draft(finding(impact="huge"), finding(check="vibes"), finding(), finding(title="Duplicate"), finding(evidence=[]),
                resolved=[{"id": "prompts.conflict.00000000", "evidence": "x"}], extra={"score": 87})
    result, error = setup.save(capsys, monkeypatch, bad, *ONLY)
    assert result is None and not (tmp_path / "history").exists()
    for expected in ("impact must be", "check 'vibes'", "merge them", "evidence needs", "not a known open finding", "unknown field 'score'"):
        assert expected in error


def test_measurements_compare_only_like_with_like(setup, capsys, monkeypatch):
    setup.transcript("s1.jsonl", [response("m1")])
    args = ("--dimensions", "tokens")
    first, _ = setup.save(capsys, monkeypatch, draft(dims=("tokens",)), *args)
    assert "nothing comparable yet" in Path(first["report"]).read_text()
    second, _ = setup.save(capsys, monkeypatch, draft(dims=("tokens",)), *args)
    assert "Compared with the last audit" in Path(second["report"]).read_text()
    assert "->" in setup.store(capsys, "compare")[1].splitlines()[-1]
    third, _ = setup.save(capsys, monkeypatch, draft(dims=("tokens",)), *args, "--since", "30d")
    assert "nothing comparable yet" in Path(third["report"]).read_text()
    assert "Measurements not compared" in setup.store(capsys, "compare")[1]


def test_compare_separates_resolved_from_unassessed(setup, capsys, monkeypatch):
    assert "needs two" in setup.store(capsys, "compare")[1]
    one, _ = setup.save(capsys, monkeypatch, draft(finding(), finding(subject="CLAUDE.md")), *ONLY)
    ids = {f["id"] for f in one["findings"]}
    fixed = finding_id("prompts", "stale-reference", "AGENTS.md", setup.root)
    setup.save(capsys, monkeypatch, draft(resolved=[{"id": fixed, "evidence": "Checked."}]), *ONLY)
    out = setup.store(capsys, "compare")[1]
    assert re.search(rf"Verified resolved: 1\n  {re.escape(fixed)}", out)
    assert re.search(rf"Not assessed in the later audit: 1\n  {re.escape((ids - {fixed}).pop())}", out)
    assert setup.store(capsys, "compare", "2", "2")[0] == 2


class Page(HTMLParser):
    VOID = {"meta", "br", "link", "img", "input"}

    def __init__(self, html: str) -> None:
        super().__init__()
        self.open, self.tags, self.attrs = [], [], []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs += attrs
        if tag not in self.VOID:
            self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open.pop() == tag


def test_report_escapes_content_and_is_self_contained(setup, capsys, monkeypatch):
    attack = '"><script>alert(1)</script><img src=x onerror=alert(1)>'
    nasty = finding(title=attack, recommendation=attack, subject=attack, evidence=[{"source": attack, "detail": f"{attack} {SECRET} a@b.co"}])
    saved, _ = setup.save(capsys, monkeypatch, draft(nasty, summary=attack, open_questions=[attack], limitations=[attack]), *ONLY)
    setup.store(capsys, "accept", saved["findings"][0]["id"], "--reason", attack)
    for path in (saved["report"], saved["index"]):
        html = Path(path).read_text()
        page = Page(html)
        assert page.open == [] and "img" not in page.tags and page.tags.count("script") == ("reports" in path)
        assert not [a for a, _ in page.attrs if a.startswith("on")]
        assert SECRET not in html and "a@b.co" not in html
        assert "default-src 'none'" in html and not re.search(r"https?://|@import|url\(", html)
    assert SECRET not in "".join(p.read_text() for p in Path(saved["index"]).parent.rglob("*.json"))


def test_report_is_deterministic_and_private(setup, capsys, monkeypatch):
    saved, _ = setup.save(capsys, monkeypatch, draft(finding()), *ONLY)
    report = Path(saved["report"])
    before = report.read_text()
    assert setup.store(capsys, "history")[0] == 0
    assert report.read_text() == before
    assert stat.S_IMODE(report.stat().st_mode) == 0o600
    assert stat.S_IMODE(report.parent.stat().st_mode) == 0o700


def test_clean_audit_is_valid(setup, capsys, monkeypatch):
    saved, _ = setup.save(capsys, monkeypatch, draft(), *ONLY)
    assert "Nothing needs attention" in Path(saved["report"]).read_text()


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_every_check_is_documented(dimension):
    text = (SKILL / "references" / f"{dimension}.md").read_text()
    assert [c for c in CHECKS[dimension] if f"`{c}`" not in text] == []


def test_skill_is_manual_lean_and_portable():
    text = (SKILL / "SKILL.md").read_text()
    assert "disable-model-invocation: true" in text and "disallowed-tools:" in text
    assert len(text.splitlines()) < 150
    for name in re.findall(r"references/([\w-]+\.md)", text):
        assert (SKILL / "references" / name).exists()
    everything = "".join(p.read_text() for p in SKILL.rglob("*") if p.suffix in {".md", ".py"} and "tests" not in p.parts)
    assert not re.search(r"/Users/\w|/home/\w", everything)


def test_documented_draft_example_parses():
    import store
    text = (SKILL / "references" / "draft-format.md").read_text().split("```")[1]
    parsed, errors = store.parse_draft(text)
    assert errors == [] and "{" not in text
    plan = {"dimensions": ["prompts"]}
    known = {"prompts.conflict.1a2b3c4d": {"state": "open"}}
    assert store.validate(parsed, plan, known, SKILL) == []
    assert parsed["findings"][0]["evidence"] == [{"source": "docs/AGENTS.md:14", "detail": "Points to notes/old/, which does not exist"}]


def test_wrapped_or_misplaced_lines_are_reported():
    import store
    _, errors = store.parse_draft("summary: ok\ntitle: too early\nwrapped text without a key")
    assert len(errors) == 2


def test_demo_pages_are_current_synthetic_and_private(tmp_path, monkeypatch):
    import build_demo
    monkeypatch.setenv("WORKSPACE_DETOX_HOME", str(tmp_path / "never-used"))
    built = build_demo.build(tmp_path / "out")
    assert not (tmp_path / "never-used").exists()  # the demo never touches real history
    for path in built:
        html = path.read_text()
        committed = SKILL / path.relative_to(tmp_path / "out")
        assert committed.read_text() == html, f"{committed.name} is stale: run python3 scripts/build_demo.py"
        assert not re.search(r"/Users/|/home/\w|@\w+\.\w", html) and "https://" not in html and "northwind-demo" in html
        assert "invented" in html.lower() or path.name == "demo-history.html"
    page = (tmp_path / "out" / "demo.html").read_text()
    for state in ("New", "Persistent", "Recurring", "Accepted", "Resolved", "Not rechecked"):
        assert f'class="status">{state}<' in page, state
