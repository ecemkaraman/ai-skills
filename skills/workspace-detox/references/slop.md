# AI slop and complexity (`slop`)

This dimension needs the most judgement and has the weakest automatic evidence. Report few findings, each tied to a cost someone pays: context, maintenance, confusion or delay.

| Check | Report when | Common false alarm |
|---|---|---|
| `overengineering` | Layers, options or abstractions with one caller or no second use case | Structure that a security or data rule requires |
| `dormant` | Built, documented, and untouched, yet still referenced by instructions that load | Intentionally parked work that says so |
| `doc-bloat` | Documents restate code or each other, or no one and nothing reads them | Decision records |
| `excess-guardrails` | Several rules guard against one unlikely problem, or repeat what a tool already enforces | Any safeguard on data, money, publishing or credentials |
| `overconditioning` | Style rules and examples so dense that output turns uniform or instructions compete | Brand or voice rules that the user maintains and values |
| `unproven-infrastructure` | Trackers, registries, schedulers or agents that have not changed a decision or saved work | Something built within the last few weeks |

Useful evidence: last change dates, references from launch files, number of callers, whether outputs were ever used, size against purpose. Look for a process that produces documents about the process.

Ask of each candidate: what breaks if it disappears? If the honest answer is "unknown", put it in `open_questions` instead of `findings`.

Deliberate experiments are not slop. If the user labels something as an experiment, only report costs it imposes on other work.
