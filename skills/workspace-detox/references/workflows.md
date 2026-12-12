# Workflow efficiency (`workflows`)

Start from `usage` in the digest: `tools` (errors, result sizes), `repeat_reads`, `repeat_image_views_total`, `repeated_full_writes`, `repeated_identical_commands`, `top_sessions`, `by_thread`.

| Check | Report when | Common false alarm |
|---|---|---|
| `recurring-friction` | The same obstacle or workaround appears in several sessions | A one-off environment problem |
| `repeated-reads` | The same unchanged file is read again and again | Reads after compaction, or after a shell command changed the file |
| `repeated-failures` | A tool fails often for the same reason | Failed searches and tests that are part of normal work |
| `orchestration` | Subagents or multi-step pipelines do what one step would | Parallel work that really saved time or protected context |
| `iteration-churn` | Many render and review rounds before acceptance in routine work | Creative exploration, where rounds are the work |
| `full-regeneration` | Whole files are rewritten for small changes | Small or generated files |

A repeated image view usually means a new render, not a wasted read. It is evidence of iteration count.

Work out rates, not just totals: errors per call, rounds per finished item. One bad session is an anecdote. Look for the pattern in at least two sessions before calling it recurring, and otherwise mark it `suspected`.

Good recommendations name the smallest fix: a missing instruction, a saved command, a check placed earlier, an edit in place of a rewrite. If the user ran `/insights`, its report is at `~/.claude/usage-data/report.html`; use it as a lead and do not copy personal content from it.
