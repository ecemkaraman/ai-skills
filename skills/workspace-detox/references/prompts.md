# Instruction hygiene (`prompts`)

Start from `prompts` in the digest: what loads at launch, recent changes, missing paths, duplicate paragraphs, memory index.

| Check | Report when | Common false alarm |
|---|---|---|
| `stale-reference` | An instruction names a file, command, skill or tool that is gone, and an agent would act on it | `missing_path_leads` includes paths relative to another folder, examples, and files created at runtime |
| `conflict` | Two instructions that load together demand different behaviour | A project file that says it overrides the global one. Precedence is not conflict |
| `duplicate-rule` | The same rule is maintained in two files that load together or can drift apart | Copies in third-party repos; tool-generated blocks; deliberate pointers |
| `historical-clutter` | Dated logs, finished tasks or old decisions sit in a file that loads often | A past decision that still prevents a repeat mistake |
| `memory-drift` | A memory entry contradicts the current files, or the index and files disagree | Old but still true preferences |
| `wrong-source-of-truth` | Agents are sent to a copy, a summary or a retired location | Generated copies that name their source |
| `oversized-launch-file` | A file loaded at launch holds detail that most tasks do not need | A long file made of short, used, specific rules. Official guidance is a target of 200 lines, not a limit |

Verify conflicts by quoting both lines. Check stale paths from the file's own folder and from the project root. For anything reported, say which sessions load it: every session, one project, or on demand.

`CLAUDE.md` loads from the working directory upward. Subfolder files load when Claude touches that folder. `AGENTS.md` is read natively only when no `CLAUDE.md` exists in the working directory or above, otherwise through an `@` import.

If the user ran `/doctor prompt-audit` in this conversation, reuse its results and list it under `diagnostics` as `user_supplied`.
