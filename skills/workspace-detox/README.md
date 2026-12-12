# Workspace Detox

A Claude Code skill that audits your workspace and tells you, with evidence, what makes it slower, costlier or less reliable. It is read-only until you approve a specific finding.

Over time a workspace collects instructions that contradict each other, skills nobody uses, connectors that load into every session, and habits that quietly inflate token use. Workspace Detox measures what it can, checks what it finds against the source, and keeps a history so you can see whether things are improving.

**See it first, no install needed.** These pages are built from invented data for a fictional project, using the real report renderer. Clone or unzip, then open them in a browser:

- [`demo.html`](demo.html): a full audit report, with working filters
- [`demo-history.html`](demo-history.html): audit history and trends across three audits

![The top of a sample report: summary, what to fix first, results by dimension and filters](docs/preview-report.png)

![The history page: trends between audits, open findings and accepted decisions](docs/preview-history.png)

## What it audits

| Dimension | Argument | Looks at |
|---|---|---|
| Instruction hygiene | `prompts` | Stale references, conflicting or duplicated rules, historical clutter, memory drift, wrong sources of truth |
| Capability hygiene | `skills` | Unused or overlapping skills, plugins, MCP servers, hooks and agents; what each adds to every session |
| Token efficiency | `tokens` | Standing and per-session context, cache reads and writes, session growth, expensive patterns, model choice |
| AI slop and complexity | `slop` | Overengineering, dormant features, documentation bloat, excess guardrails, infrastructure that has not proven useful |
| Workflow efficiency | `workflows` | Repeated reads, recurring failures, needless orchestration, rewrites where an edit would do |
| Configuration and security | `config` | Installation health, drift, broken integrations, permissions, hooks, exposed credentials |

It separates unused from unnecessary, tokens spent during a skill from that skill's own overhead, and demonstrated waste from suspected waste. It will not recommend weakening a security safeguard to save tokens.

## Install

You need Claude Code and Python 3.9 or later. There is nothing to install beyond the folder. Tested on macOS with Claude Code 2.1.346; Linux should work, and Windows is untested.

**From the ZIP** (the `workspace-detox-1.0.0.zip` file attached to the release):

```bash
unzip workspace-detox-1.0.0.zip -d ~/.claude/skills/     # all projects
unzip workspace-detox-1.0.0.zip -d .claude/skills/       # or one project
```

**From the repository:**

```bash
git clone https://github.com/ecemkaraman/ai-skills.git
cp -r ai-skills/skills/workspace-detox ~/.claude/skills/
```

Start a new session and type `/workspace-detox`. The skill runs only when you call it, so it adds nothing to your other sessions. To uninstall, delete the folder. To delete the history too, remove `~/.workspace-detox`.

## Use

```
/workspace-detox                                  quick audit, last 14 days
/workspace-detox deep                             comprehensive audit, last 30 days
/workspace-detox tokens workflows --since 6w      chosen dimensions and lookback
/workspace-detox deep prompts --path docs         one folder
/workspace-detox are my plugins worth their cost  plain language works too
/workspace-detox --no-save                        one-off, nothing added to history
/workspace-detox --dry-run                        show the plan, change nothing
/workspace-detox history                          past audits and trends
/workspace-detox compare                          latest two audits, or give two IDs
/workspace-detox accept <finding-id> <reason>     keep something as it is
```

A quick audit checks recent changes, earlier findings and obvious outliers. A deep audit also looks across projects for conflicts, compares patterns over the lookback, and questions architecture.

**How often:** a quick audit every one to two weeks, or after an intensive building session. A deep audit every one to three months, or when friction builds up. Nothing is scheduled for you, and it does not run on its own.

After an audit, reply with the findings you want fixed. Claude shows what it will change, and how to undo it, before touching anything.

## The report

Each audit produces one self-contained HTML file: no network requests, no scripts from elsewhere, nothing to install. It contains the workspace, mode, scope and coverage, the findings to start with, results for each of the six dimensions, and every finding with its evidence, impact, confidence, recommended action and trade-off. Findings can be filtered by category, impact and status. Context and token measurements come with a comparison against the last comparable audit, plus the decisions only you can make and the limits of what was seen. There is deliberately no single health score.

A terminal summary and the report path are printed when the audit finishes.

## Audit memory

Every audit is saved as JSON, and the HTML is generated from it. History lives in `~/.workspace-detox/<workspace>-<hash>/`:

```
audits/        one JSON record per audit
reports/       one HTML report per audit
index.html     history page with trends
decisions.json findings you chose to keep as they are
```

A finding keeps the same ID between audits, so reports show what is new, persistent, recurring, resolved or accepted. A finding counts as resolved only when an audit actually checked it. If a later audit did not look, it is shown as not rechecked. Findings you accept are listed but not recommended again.

## How it works

1. `scripts/collect.py` gathers evidence once: Claude Code's own `claude doctor`, `/context`, `/usage` and `/skill-doctor`, an inventory of your configuration, and token totals from local transcripts. Only a short digest reaches the model.
2. Claude opens the sources behind the leads and judges them.
3. `scripts/store.py` checks the result, matches it against earlier audits and saves it. `scripts/render.py` turns the record into the report.

`/doctor prompt-audit` and `/insights` use the model on your behalf, so you run them yourself if you want them. The skill never claims to have run a diagnostic it could not.

## Privacy

- The skill's scripts make no network requests, and reports load nothing from the network. As with any Claude Code work, what Claude reads during an audit goes to your model provider.
- Transcripts are read locally for counts, sizes, tool names and file paths. Prompts, replies and command text are never stored.
- Secret-shaped strings, email addresses and your home path are removed before anything is saved. Detection is pattern-based, so read a report before sharing it. File and folder names do appear in it.
- History is readable only by your user. Set `WORKSPACE_DETOX_HOME` to keep it elsewhere.
- The native diagnostics start short headless Claude Code sessions, which run start-up hooks and connect MCP servers. They run only in folders you have already trusted in Claude Code. Use `--no-diagnostics` to avoid them entirely.
- The demo pages and screenshots in this repository contain only invented data.

## Limitations

- During the audit the Edit and Write tools are removed. Shell commands still follow your normal permission settings, so this is a strong guard, not a sandbox.
- Token data covers this machine only, and only as far back as Claude Code keeps transcripts (30 days by default). The transcript format is not a documented interface and may change.
- Costs are API list-price equivalents from a dated price table in `scripts/tokens.py`. They are for comparing proportions, not a bill, and subscription limits are counted differently. In testing they came out 1 to 6% below Claude Code's own per-session figures. Models missing from the table are listed as unpriced.
- Tokens recorded while a skill was active include the task itself. They are not that skill's overhead.
- Work areas are inferred from file tools. Edits made through shell commands are not seen.
- Findings are a model's judgement on measured evidence. Each states its confidence and whether the problem was demonstrated or only suspected.
- History is tied to the workspace path. If you move the workspace, rename its folder in `~/.workspace-detox` to the name `--dry-run` shows.

## Develop

```bash
python3 -m pytest tests -q          # synthetic data only; no model calls, no reads of your home folder
python3 scripts/build_demo.py       # rebuild demo pages after changing scripts/render.py
```

A test fails if the committed demo pages no longer match the renderer.

MIT licensed.
