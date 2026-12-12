# Native diagnostics

Checked against the official documentation and Claude Code 2.1.346 on 2026-12-12. If behaviour differs on this version, trust what the collector reports.

| Diagnostic | How it is used here |
|---|---|
| `claude doctor` (terminal) | Run by the collector. Read-only installation check |
| `/context`, `/usage` | Run by the collector with `claude -p`. The documentation does not state this works, but both returned results with no model turns |
| `/skill-doctor` | Same. Needs 2.1.252 or later |
| `/doctor`, `/doctor prompt-audit` | Not run. They use the model and can propose fixes, so the user starts them. `prompt-audit` needs 2.1.283 or later |
| `/insights` | Not run. It analyses session content, so the user decides. If `~/.claude/usage-data/report.html` exists and is recent, it can be a lead |
| `/skills`, `/plugin`, `/mcp`, `/hooks`, `/permissions`, `/memory` | Interactive. Suggest them for applying a change |

Rules:

- Report a diagnostic as run only if the digest says `run`, or the user ran it and its output is in this conversation (`user_supplied`). Copy `unavailable`, `failed` and `skipped` as they are.
- In a deep audit, if `/doctor prompt-audit` has not been run, mention once at the end that the user can run it and then repeat `/workspace-detox prompts`. Do not wait for it.
- `claude -p` starts a short headless session: start-up hooks run and MCP servers connect, as in any session. The collector therefore skips all diagnostics in a folder the user has not trusted. `--no-diagnostics` always skips them.
- `claude plugin details NAME` shows one plugin's contents and projected token cost. Use it when a specific plugin is in question.
