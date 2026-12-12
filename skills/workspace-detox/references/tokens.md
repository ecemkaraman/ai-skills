# Token efficiency (`tokens`)

Start from `usage` and `standing_context` in the digest.

| Check | Report when | Common false alarm |
|---|---|---|
| `launch-context` | Sessions start large, and named parts of it are rarely needed | Size alone, with nothing removable identified |
| `session-growth` | Long sessions span unrelated tasks, or reach compaction repeatedly | One large, coherent task |
| `cache-rebuild` | Returning to a large idle session rewrites its context often enough to cost something | Occasional rebuilds; a model or tool change |
| `expensive-pattern` | One repeated step (large outputs, screenshots, whole-file dumps) drives cost | High totals from high output |
| `redundant-calls` | The same read or command repeats with nothing changed between | Rereads after compaction or after a shell command changed the file |
| `model-choice` | Routine, well-specified work runs on the costliest model or a high effort level, with a lower one known to work | Any claim about quality that was not tested |

How to read the numbers:

- `usd` is an API list-price equivalent. Use it for proportions. It is not the user's bill, and subscription limits count differently.
- Cache reads usually dominate token volume but are the cheapest kind. Compare cost shares, not token shares. High cache reads mean caching works; the lever is context size times number of requests.
- `median_start_context` is what sessions really start with. `standing_context` comes from a headless session and is often much smaller. If they differ a lot, report the observed figure and say the gap is unexplained unless you can explain it.
- `by_active_skill` covers the whole session while a skill was active. Never present it as the skill's overhead.
- `by_area` uses the folder with most file activity. Edits through shell commands are not seen.
- Windows longer than transcript retention are incomplete. Compare `oldest_transcript` with `since`.

Label each costly area as experimentation, development or routine production, from the folder, skills and task. If you cannot tell, say so. Savings are estimates until measured after the change.
