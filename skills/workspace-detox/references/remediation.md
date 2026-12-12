# Applying approved changes

Only for findings the user named in this conversation. Approval for one finding does not cover another.

1. **State the change** for each finding: files affected, what goes, what stays, how to undo it. Confirm again before deleting anything, or touching permissions, credentials or anything outside the workspace.
2. **Check for other work.** Run `git status` where there is a repo. Leave unrelated changes alone, and stop if someone else's edits overlap.
3. **Keep a way back.** In a clean repo, git is enough. Otherwise copy the original to a temporary folder and give its path. Prefer disabling or archiving to deleting.
4. **Make the smallest edit.** Before condensing instructions, list the rules the file contains. Afterwards, confirm each one is kept, moved, or dropped on purpose. Never drop a safeguard silently.
5. **Verify.** Search for leftover references. Run a relevant check if one exists. If nothing was run, say so.
6. **Measure.** Collect again with the same flags: `collect.py --dimensions <dim> --no-diagnostics`. Report before and after for file sizes and listing cost. Session cost changes show up only after new sessions, so say they are not yet measured.

Do not mark findings as resolved by hand. The next audit confirms them. Do not commit unless the user or the project's instructions say to. If the user declines a finding, offer `accept` so it is not recommended again.
