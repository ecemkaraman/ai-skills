# Draft format

Plain lines, one `key: value` per line, never wrapped. ` | ` separates two parts. IDs, statuses, dates, measurements and collected diagnostics are added for you.

```
summary: Two or three plain sentences on the state of the workspace and the most useful next step.
coverage prompts: assessed | Launch files and 6 of 14 project files
resolved prompts.conflict.1a2b3c4d: What you checked and saw
diagnostic /doctor prompt-audit: user_supplied | Run by the user in this conversation
question: A choice that depends on the user's intent
limitation: What this audit could not see

finding: prompts/stale-reference | docs/AGENTS.md
title: docs/AGENTS.md sends agents to a deleted folder
impact: medium
confidence: high
basis: demonstrated
evidence: docs/AGENTS.md:14 | Points to notes/old/, which does not exist
why: Who or what pays, how often, with a number if one was measured.
action: One specific, reversible action.
trade-off: What could be lost, or None found.
```

Every finding needs all of these lines. Repeat `finding`, `evidence`, `coverage`, `resolved`, `question` and `limitation` as needed. Put everything else first and findings last. Levels are `high`, `medium` or `low`; basis is `demonstrated` or `suspected`.

- **Identity** is `dimension/check | subject`. Use the main file path, or the capability's name, as the subject, with no line number or commentary. To report a prior finding again, reuse its exact subject and check from `prior`.
- `check` comes from the dimension's reference table. Use `other-<slug>` only when nothing fits.
- One finding per root cause. Several stale paths in one file are one finding with several `evidence` lines.
- **Impact:** high means a wrong action, a security exposure or a large measured cost. Medium means regular friction or cost. Low means tidy-up. Do not raise it to get attention.
- **Prior open findings:** still present is a `finding`; checked and gone is a `resolved` line with evidence; not checked goes nowhere. It is then shown as not rechecked, never as resolved.
- `coverage` is required for each dimension in scope: `assessed`, `partial` or `not_assessed`, with a note on what was sampled.
- Never include secrets, personal content, or quotes from conversations. Paths and short quotes from instruction files are fine.
