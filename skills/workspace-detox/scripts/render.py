"""Deterministic HTML for audit reports and the history index.

Self-contained pages: no network requests, no dependencies. Every value is escaped, and a content
security policy blocks any script except the one written here.
"""
from __future__ import annotations

import base64
import hashlib
from html import escape
from typing import Any, Iterable, Optional

from common import DIMENSIONS, LEVELS

# (key, label, unit). Order is the order shown in reports, trends and terminal comparisons.
HEADLINES = [
    ("observed_start_context", "Median context at session start", "tokens"),
    ("observed_peak_context", "Median peak context per session", "tokens"),
    ("usd_per_active_day", "API list-price equivalent per active day", "usd"),
    ("standing_context", "Standing context reported by /context", "tokens"),
    ("launch_instructions", "Instruction files loaded at launch (estimate)", "tokens"),
    ("skills_configured", "Skills found in user and project folders", "count"),
]
KIND_LABELS = {"read": "Cache reads", "write_1h": "Cache writes, 1 hour", "write_5m": "Cache writes, 5 minutes",
               "input": "Fresh input", "output": "Output"}
STATUS_LABELS = {"new": "New", "persistent": "Persistent", "recurring": "Recurring", "accepted": "Accepted",
                 "resolved": "Resolved", "not_rechecked": "Not rechecked"}
COVERAGE_LABELS = {"assessed": "Assessed", "partial": "Partly assessed", "not_assessed": "Not assessed"}

CSS = """
:root{color-scheme:light dark;--ground:#edf2f0;--paper:#fff;--ink:#182724;--muted:#53645f;--rule:#c9d4d0;--data:#0f6b5c;
--tint:#dbe9e5;--high:#a4262c;--medium:#855600;--low:#53645f}
@media(prefers-color-scheme:dark){:root{--ground:#13201d;--paper:#1a2a26;--ink:#e3ece9;--muted:#9fb2ac;--rule:#364843;--data:#5cc2ac;
--tint:#29403a;--high:#f59a97;--medium:#e6b862;--low:#9fb2ac}}
*{box-sizing:border-box}
body{margin:0;background:var(--ground);color:var(--ink);font:1rem/1.55 "Avenir Next",Avenir,"Segoe UI Variable Text","Segoe UI",system-ui,sans-serif;
font-variant-numeric:tabular-nums;overflow-wrap:break-word}
main{max-width:68rem;margin:0 auto;padding:clamp(1.25rem,4vw,3.5rem) clamp(1rem,4vw,3rem) 4rem}
h1{font-size:clamp(1.9rem,4.5vw,2.9rem);line-height:1.1;letter-spacing:-.02em;margin:0 0 1rem;font-weight:650;text-wrap:balance}
h2{font-size:1.4rem;line-height:1.25;margin:3.5rem 0 .4rem;font-weight:650;letter-spacing:-.01em}
h3{font-size:1rem;margin:2rem 0 .3rem;font-weight:650}
p{margin:.3rem 0 .9rem;max-width:44rem}a{color:var(--data)}
.lead{font-size:1.15rem;line-height:1.5}.note{color:var(--muted);font-size:.92rem}
header{display:grid;gap:1.5rem 3.5rem}
@media(min-width:56rem){header{grid-template-columns:minmax(0,1fr) 18rem}}
dl{margin:0}.facts{font-size:.92rem;align-self:end}.facts div{display:flex;gap:1rem;padding:.35rem 0;border-top:1px solid var(--rule)}
.facts dt{color:var(--muted);flex:0 0 5.5rem}.facts dd{margin:0;min-width:0}
.sheet{background:var(--paper);border-radius:6px;padding:.4rem 1.25rem;margin-top:1rem}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.95rem}
th,td{text-align:left;padding:.65rem 1.1rem .65rem 0;vertical-align:top;border-top:1px solid var(--rule)}
thead th{border-top:0;color:var(--muted);font-weight:500;font-size:.88rem}tbody th{font-weight:600}
.num{text-align:right;white-space:nowrap}th.num:last-child,td.num:last-child{padding-right:0}
@media(max-width:40rem){thead{display:none}tr,tbody th{display:block}tr{border-top:1px solid var(--rule);padding:.6rem 0}tr:first-child{border-top:0}
th,td{border:0;padding:.15rem 0}td,td.num{display:grid;grid-template-columns:8.5rem minmax(0,1fr);gap:.75rem;text-align:left;white-space:normal}td::before{content:attr(data-label);color:var(--muted)}}
ol.first{padding-left:1.5rem;margin:.8rem 0}ol.first li{padding:.35rem 0 .35rem .3rem;max-width:48rem}ol.first b{font-weight:650}
.filters{display:flex;flex-wrap:wrap;gap:.75rem 1.25rem;align-items:end;margin:1rem 0 0}
.filters label{display:grid;gap:.2rem;font-size:.88rem;color:var(--muted)}
select,button{font:inherit;font-size:.95rem;color:var(--ink);background:var(--paper);border:1px solid var(--rule);border-radius:4px;padding:.45rem .7rem;min-height:2.6rem}
button{cursor:pointer}:focus-visible{outline:3px solid var(--data);outline-offset:2px}
#count{margin:0 0 .55rem;color:var(--muted);font-size:.92rem}
details.finding{border-top:1px solid var(--rule)}details.finding:first-child{border-top:0}
.finding summary{display:grid;grid-template-columns:5.2rem minmax(0,1fr) auto;gap:.2rem 1rem;padding:.9rem 0;cursor:pointer;list-style:none;align-items:baseline}
.finding summary::-webkit-details-marker{display:none}.finding summary:hover .title{text-decoration:underline;text-underline-offset:3px}
.title{font-weight:600}.where{color:var(--muted);font-size:.9rem;display:block;font-weight:400}.status{font-size:.9rem;color:var(--muted)}
.impact{font-size:.9rem;font-weight:650;color:var(--low);white-space:nowrap}
.impact::before{content:"";display:inline-block;width:.6rem;height:.6rem;margin-right:.45rem;border:2px solid currentColor;border-radius:50%}
.impact.high{color:var(--high)}.impact.high::before{background:currentColor}
.impact.medium{color:var(--medium)}.impact.medium::before{background:linear-gradient(0deg,currentColor 50%,transparent 50%)}
.body{padding:0 0 1.4rem}.body dl{display:grid;gap:.9rem}.body dt{font-weight:600;font-size:.92rem}.body dd{margin:.1rem 0 0;max-width:46rem}
.body ul{margin:.1rem 0;padding-left:1.1rem}
@media(min-width:44rem){.body{padding-left:6.2rem}.body dl>div{display:grid;grid-template-columns:9rem minmax(0,1fr);gap:1rem}}
@media(max-width:36rem){.finding summary{grid-template-columns:1fr auto}.finding .title{grid-column:1/-1;grid-row:2}}
td code{white-space:nowrap}code{font:.88em/1.4 ui-monospace,"SF Mono",Menlo,Consolas,monospace;overflow-wrap:anywhere}
.bars{display:grid;gap:.55rem;margin:1rem 0}.bar{display:grid;grid-template-columns:minmax(7rem,15rem) minmax(0,1fr) 5.5rem;gap:1rem;align-items:center;font-size:.93rem}
.track{position:relative;height:.85rem;background:var(--tint);border-radius:2px}.fill{position:absolute;top:0;bottom:0;background:var(--data);border-radius:2px;min-width:2px}
.bar .num{font-size:.9rem}.ranges .bar{grid-template-columns:minmax(6rem,15rem) minmax(0,1fr) 9rem}.pair .bar{grid-template-columns:11rem minmax(0,1fr) 4.5rem}
@media(max-width:36rem){.bars .bar{grid-template-columns:minmax(0,1fr) auto;gap:.15rem 1rem}.bar .track{grid-column:1/-1;grid-row:2}}
.days{display:flex;align-items:end;gap:2px;height:8rem;border-bottom:1px solid var(--rule);margin-top:1rem}
.days i{flex:1 1 0;background:var(--data);border-radius:3px 3px 0 0;min-height:1px}.ends{display:flex;justify-content:space-between;color:var(--muted);font-size:.88rem;margin-top:.3rem}
.pair{display:grid;gap:0 3.5rem}@media(min-width:56rem){.pair{grid-template-columns:1fr 1fr}}
details.more{margin:1rem 0}details.more summary{cursor:pointer;font-weight:600;padding:.4rem 0}
.worse{color:var(--high)}[hidden]{display:none!important}
@media print{body{background:#fff}.filters{display:none}}
"""

JS = """
(()=>{const f=[...document.querySelectorAll('select[data-filter]')],r=[...document.querySelectorAll('details.finding')],
c=document.getElementById('count'),b=document.getElementById('expand');if(!c)return;
const go=()=>{let n=0;for(const x of r){const s=f.every(y=>!y.value||x.dataset[y.dataset.filter]===y.value);x.hidden=!s;n+=s}
c.textContent=n+' of '+r.length+' shown'};f.forEach(x=>x.addEventListener('change',go));
b.addEventListener('click',()=>{const o=b.dataset.open!=='1';r.forEach(x=>{x.open=o});b.dataset.open=o?'1':'';b.textContent=o?'Collapse all':'Expand all'});
addEventListener('beforeprint',()=>r.forEach(x=>{x.open=true}));go()})();
"""


def e(value: Any) -> str:
    return escape(str(value), quote=True)


def status_of(finding: dict[str, Any], decisions: dict[str, Any]) -> str:
    return "accepted" if finding["id"] in decisions else finding["status"]


def amount(value: Optional[float], unit: str = "tokens") -> str:
    if value is None:
        return "Not measured"
    if unit == "usd":
        return f"${value:,.2f}"
    if unit == "count" or abs(value) < 1_000:
        return f"{value:,.0f}"
    scale, suffix = next((s, x) for s, x in ((1e9, "B"), (1e6, "M"), (1e3, "k")) if abs(value) >= s)
    return f"{value / scale:,.1f}{suffix}"


def page(title: str, body: str, script: str = "") -> str:
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    policy = f"default-src 'none'; style-src 'unsafe-inline'; script-src {chr(39) + 'sha256-' + digest + chr(39) if script else chr(39) + 'none' + chr(39)}; base-uri 'none'; form-action 'none'"
    return (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{policy}">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)}</title><style>{CSS}</style></head>'
            f'<body><main>{body}</main>{f"<script>{script}</script>" if script else ""}</body></html>\n')


def table(heads: list[tuple[str, bool]], rows: Iterable[list[str]]) -> str:
    """heads: (label, numeric). Cells are already-escaped HTML; the first cell is a row header."""
    head = "".join(f'<th scope="col"{" class=num" if num else ""}>{e(label)}</th>' for label, num in heads)
    body = "".join("<tr>" + "".join(
        f'<th scope="row">{cell}</th>' if i == 0 else f'<td{" class=num" if heads[i][1] else ""} data-label="{e(heads[i][0])}">{cell or "None"}</td>'
        for i, cell in enumerate(row)) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def bars(rows: list[tuple[str, float, float, str]], kind: str = "") -> str:
    """rows: (label, start fraction, width fraction, value label)."""
    return f'<div class="bars {kind}">' + "".join(
        f'<div class="bar" title="{e(label)}: {e(value)}"><span>{e(label)}</span><span class="track">'
        f'<span class="fill" style="left:{start * 100:.2f}%;width:{width * 100:.2f}%"></span></span><span class="num">{e(value)}</span></div>'
        for label, start, width, value in rows) + "</div>"


def _day(stamp: str) -> str:
    return stamp[:10]


def _finding(finding: dict[str, Any], decisions: dict[str, Any]) -> str:
    status, decision = status_of(finding, decisions), decisions.get(finding["id"])
    rows: list[tuple[str, str]] = []
    if isinstance(finding["evidence"], list):
        rows.append(("Evidence", "<ul>" + "".join(f'<li><code>{e(x["source"])}</code>: {e(x["detail"])}</li>' for x in finding["evidence"]) + "</ul>"))
        rows += [("Impact", e(finding["impact_note"])), ("Recommended action", e(finding["recommendation"])), ("Trade-off", e(finding["trade_off"])),
                 ("Confidence", f'{e(finding["confidence"].capitalize())}. {"Demonstrated by the evidence above." if finding["basis"] == "demonstrated" else "Suspected, not yet demonstrated."}')]
    else:
        rows.append(("What was checked" if status == "resolved" else "Status", e(finding["evidence"])))
    if decision:
        rose = LEVELS.index(finding["impact"]) < LEVELS.index(decision["impact"])
        rows.insert(0, ("Your decision", f'Keep as is since {e(decision["decided"])}: {e(decision["reason"])}'
                        + (f' <strong class="worse">Impact was {e(decision["impact"])} when you accepted it and is {e(finding["impact"])} now.</strong>' if rose else "")))
    rows += [("First seen", e(finding["first_seen"])), ("Finding ID", f'<code>{e(finding["id"])}</code>')]
    subject = f' in <code>{e(finding["subject"])}</code>' if finding.get("subject") else ""
    return (f'<details class="finding" data-category="{e(finding["dimension"])}" data-impact="{e(finding["impact"])}" data-status="{status}"><summary>'
            f'<span class="impact {e(finding["impact"])}">{e(finding["impact"].capitalize())}</span><span class="title">{e(finding["title"])}'
            f'<span class="where">{e(DIMENSIONS[finding["dimension"]])}{subject}</span></span><span class="status">{STATUS_LABELS[status]}</span></summary>'
            '<div class="body"><dl>' + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in rows) + "</dl></div></details>")


def _select(name: str, label: str, options: list[tuple[str, str]]) -> str:
    return (f'<label>{label}<select data-filter="{name}"><option value="">All</option>'
            + "".join(f'<option value="{e(v)}">{e(t)}</option>' for v, t in options) + "</select></label>")


def _measurements(record: dict[str, Any]) -> str:
    measured, base = record["measurements"], record["baseline"]
    usage, context = measured["tokens"], measured["context"]
    rows = []
    for key, label, unit in HEADLINES:
        value = measured["headline"].get(key)
        if value is None:
            continue
        row = [e(label), amount(value, unit)]
        if base:
            old = base["headline"].get(key)
            change = f"{(value - old) / old:+.0%}" if old else "n/a"
            row += [amount(old, unit), "No change" if change in ("+0%", "-0%") else change]
        rows.append(row)
    heads = [("Measure", False), ("This audit", True)] + ([(f"Audit of {_day(base['created'])} {base['created'][11:16]}", True), ("Change", True)] if base else [])
    out = ["<h2>Context and token measurements</h2>"]
    if base:
        out.append(f'<p class="note">Compared with the last audit that used the same scope and {record["days"]}-day lookback. The two windows can overlap, so part of any change is shared data.</p>')
    else:
        out.append('<p class="note">No earlier audit used the same scope, lookback and counting method, so there is nothing comparable yet.</p>')
    out.append(f'<div class="sheet">{table(heads, rows)}</div>')
    if usage and usage["totals"].get("requests"):
        totals, dollars = usage["totals"], usage["usd_by_kind"]
        kinds = list(KIND_LABELS)
        all_tokens, all_usd = sum(totals[k] for k in kinds) or 1, sum(dollars.values()) or 1
        out.append(f'<h3>Token volume and token cost are different pictures</h3><p class="note">{amount(all_tokens)} tokens over {usage["sessions"]} sessions and {usage["active_days"]} active days. '
                   'Cost is the API list-price equivalent, useful for proportions. It is not a bill, and subscription limits are counted differently.</p><div class="pair"><div><h3>Share of tokens</h3>')
        out.append(bars([(KIND_LABELS[k], 0, totals[k] / all_tokens, f"{totals[k] / all_tokens:.1%}") for k in kinds]) + "</div><div><h3>Share of cost</h3>")
        out.append(bars([(KIND_LABELS[k], 0, dollars[k] / all_usd, f"{dollars[k] / all_usd:.1%}") for k in kinds]) + "</div></div>")
        grown = [s for s in usage["top_sessions"] if s["start_context"] and s["peak_context"]][:8]
        if grown:
            widest = max(s["peak_context"] for s in grown)
            out.append('<h3>Context growth in the costliest sessions</h3><p class="note">Each bar runs from the context size at the first request to the largest size reached.</p>')
            out.append(bars([(f'{s["date"]}, {s["area"]}', s["start_context"] / widest, (s["peak_context"] - s["start_context"]) / widest,
                              f'{amount(s["start_context"])} to {amount(s["peak_context"])}') for s in grown], "ranges"))
        days = usage["by_day"]
        if len(days) > 2:
            highest = max(d["usd"] for d in days) or 1
            out.append(f'<h3>Cost per active day</h3><p class="note">Highest day: {amount(highest, "usd")} on {e(max(days, key=lambda d: d["usd"])["day"])}. Days without activity are left out.</p><div class="days" role="img" aria-label="Cost per active day, highest {amount(highest, "usd")}">')
            out.append("".join(f'<i style="height:{d["usd"] / highest * 100:.1f}%" title="{e(d["day"])}: {amount(d["usd"], "usd")}"></i>' for d in days)
                       + f'</div><div class="ends"><span>{e(days[0]["day"])}</span><span>{e(days[-1]["day"])}</span></div>')
        for key, label, title, remark in (
                ("by_area", "area", "Cost by work area", "Each session is assigned to the workspace folder where most of its file activity happened. Edits made through shell commands are not seen."),
                ("by_active_skill", "skill", "Cost while a skill was active", "These are session tokens attributed to a skill. They include the task itself, so they are not the skill's own overhead."),
                ("by_model", "model", "Cost by model", "")):
            out.append(f'<details class="more"><summary>{title}</summary>{f"<p class=note>{remark}</p>" if remark else ""}<div class="sheet">'
                       + table([(label.capitalize(), False), ("Requests", True), ("Output tokens", True), ("List-price equivalent", True)],
                               [[e(r[label]), f'{r["requests"]:,}', amount(r["output"]), amount(r["usd"], "usd")] for r in usage[key]]) + "</div></details>")
    if context:
        parts = sorted(context["categories"].items(), key=lambda i: -i[1])
        largest = parts[0][1] or 1
        out.append(f'<h3>What fills the standing context</h3><p class="note">From /context in a fresh headless session: {amount(context["total"])} tokens before any work. Interactive sessions usually start larger. '
                   f'A further {amount(context["deferred"])} of tool definitions are deferred and load only when needed.</p>')
        out.append(bars([(name, 0, size / largest, amount(size)) for name, size in parts]))
    return "".join(out)


def report(record: dict[str, Any], decisions: dict[str, Any]) -> str:
    findings = record["findings"]
    active = [f for f in findings if status_of(f, decisions) != "accepted"]
    scope = ", ".join(record["paths"]) or "Whole workspace"
    facts = [("Workspace", record["root"]), ("Audit", f"{record['mode'].capitalize()}, {len(record['dimensions'])} of {len(DIMENSIONS)} dimensions"),
             ("Scope", scope), ("Lookback", f"{record['days']} days"), ("Date", _day(record["created"]) + " " + record["created"][11:16])]
    out = [f'<header><div><h1>Workspace Detox: {e(record["workspace"])}</h1><p class="lead">{e(record["summary"])}</p></div><dl class="facts">'
           + "".join(f"<div><dt>{k}</dt><dd>{e(v)}</dd></div>" for k, v in facts) + "</dl></header>"]
    if active:
        out.append('<h2>Start with these</h2><ol class="first">' + "".join(f'<li><b>{e(f["title"])}.</b> {e(f["recommendation"])}</li>' for f in active[:3]) + "</ol>")
    rows = []
    for key, label in DIMENSIONS.items():
        coverage = record["coverage"].get(key) or {"status": "not_assessed", "note": "Not part of this audit."}
        mine = [f for f in active if f["dimension"] == key]
        levels = ", ".join(f"{n} {level}" for level in LEVELS if (n := sum(f["impact"] == level for f in mine)))
        result = levels or ("Not assessed" if coverage["status"] == "not_assessed" else "Nothing flagged")
        rows.append([e(label), e(result), COVERAGE_LABELS[coverage["status"]], e(coverage.get("note") or "")])
    out.append('<h2>Results by dimension</h2><p class="note">Counts are open findings by impact. There is no overall score, because these dimensions do not add up to one number.</p><div class="sheet">'
               + table([("Dimension", False), ("Open findings", False), ("Coverage", False), ("What was examined", False)], rows) + "</div>")
    listed = findings + [{**r, "status": "resolved"} for r in record["resolved"]] + [
        {**r, "status": "not_rechecked", "evidence": f"Open when last seen on {r['last_seen']}. This audit did not check it, so it may or may not still apply."} for r in record["not_rechecked"]]
    out.append("<h2>Findings</h2>")
    if listed:
        present = [s for s in STATUS_LABELS if any(status_of(f, decisions) == s for f in listed)]
        out.append('<div class="filters">' + _select("category", "Category", list(DIMENSIONS.items())) + _select("impact", "Impact", [(v, v.capitalize()) for v in LEVELS])
                   + _select("status", "Status", [(s, STATUS_LABELS[s]) for s in present]) + f'<button type="button" id="expand">Expand all</button><p id="count" role="status">{len(listed)} shown</p></div>')
        out.append('<div class="sheet">' + "".join(_finding(f, decisions) for f in listed) + "</div>")
        out.append('<p class="note">To keep something as it is, run <code>/workspace-detox accept</code> with the finding ID and your reason. Later audits will stop recommending it.</p>')
    else:
        out.append("<p>Nothing needs attention within the coverage above.</p>")
    out.append(_measurements(record))
    if record["open_questions"]:
        out.append("<h2>Decisions only you can make</h2><ul>" + "".join(f"<li>{e(q)}</li>" for q in record["open_questions"]) + "</ul>")
    usage = record["measurements"]["tokens"]
    limits = list(record["limitations"]) + ["Instruction and skill sizes are estimated at four characters per token."]
    if usage:
        limits += [f"Token data comes from transcripts on this machine only. The oldest one found is from {usage['oldest_transcript']}; older sessions are deleted by Claude Code's retention setting.",
                   f"Costs use API list prices checked on {usage['prices_as_of']} and run slightly low, because some background requests are not written to transcripts."]
        if usage["unpriced_requests"]:
            limits.append("No price was available for: " + ", ".join(f"{m} ({n} requests)" for m, n in usage["unpriced_requests"].items()) + ". Those requests count as $0.")
    out.append("<h2>Limitations</h2><ul>" + "".join(f"<li>{e(x)}</li>" for x in limits) + "</ul>")
    diagnostic = {"run": "Run", "unavailable": "Unavailable", "failed": "Failed", "skipped": "Skipped", "user_supplied": "Run by you"}
    out.append("<h2>Native diagnostics</h2><div class=sheet>" + table([("Diagnostic", False), ("Result", False), ("Note", False)],
               [[f'<code>{e(d.get("name", ""))}</code>', e(diagnostic.get(d.get("status"), d.get("status"))), e(d.get("note") or "")] for d in record["diagnostics"]]) + "</div>")
    return page(f"Workspace Detox: {record['workspace']}, {_day(record['created'])}", "".join(out), JS)


def index(records: list[dict[str, Any]], state: dict[str, dict[str, Any]], decisions: dict[str, Any]) -> str:
    name = records[-1]["workspace"] if records else "workspace"
    still = [f for i, f in state.items() if f["state"] == "open" and i not in decisions]
    out = [f"<h1>Audit history: {e(name)}</h1><p class=lead>{len(records)} saved audits. {len(still)} findings open, {sum(f['state'] == 'resolved' for f in state.values())} verified as resolved, {len(decisions)} accepted as they are.</p>"]
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        groups.setdefault(record["comparison_key"], []).append(record)
    trends = [g for g in groups.values() if len(g) > 1]
    out.append("<h2>Trends between comparable audits</h2>")
    if not trends:
        out.append('<p class="note">Trends appear once two audits share the same scope and lookback.</p>')
    for group in trends:
        out.append(f'<h3>{e(", ".join(group[0]["paths"]) or "Whole workspace")}, {group[0]["days"]}-day lookback</h3><div class="pair">')
        for key, label, unit in HEADLINES[:4]:
            points = [(r["created"], r["measurements"]["headline"].get(key)) for r in group[-8:]]
            points = [(day, v) for day, v in points if v is not None]
            if len(points) > 1:
                top = max(v for _, v in points) or 1
                out.append(f"<div><h3>{e(label)}</h3>" + bars([(day[:16].replace("T", " "), 0, v / top, amount(v, unit)) for day, v in points]) + "</div>")
        out.append("</div>")
    out.append("<h2>Audits</h2><div class=sheet>" + table(
        [("Date", False), ("Audit", False), ("Scope", False), ("Findings", True), ("New", True), ("Recurring", True), ("Resolved", True)],
        [[f'<a href="reports/{e(r["id"])}.html">{e(r["created"][:16].replace("T", " "))}</a>', e(f"{r['mode'].capitalize()}, {r['days']} days"), e(", ".join(r["paths"]) or "Whole workspace"),
          str(len(r["findings"])), str(sum(f["status"] == "new" for f in r["findings"])), str(sum(f["status"] == "recurring" for f in r["findings"])), str(len(r["resolved"]))]
         for r in reversed(records)]) + "</div>")
    if still:
        still.sort(key=lambda f: LEVELS.index(f["impact"]))
        out.append("<h2>Open findings</h2><div class=sheet>" + table([("Finding", False), ("Impact", False), ("Category", False), ("First seen", False), ("Last seen", False)],
                   [[e(f["title"]), f'<span class="impact {e(f["impact"])}">{e(f["impact"].capitalize())}</span>', e(DIMENSIONS[f["dimension"]]), e(f["first_seen"]), e(f["last_seen"])] for f in still]) + "</div>")
    if decisions:
        out.append("<h2>Accepted as they are</h2><div class=sheet>" + table([("Finding", False), ("Reason", False), ("Decided", False), ("ID", False)],
                   [[e(d["title"]), e(d["reason"]), e(d["decided"]), f"<code>{e(i)}</code>"] for i, d in decisions.items()]) + "</div>")
    return page(f"Audit history: {name}", "".join(out))
