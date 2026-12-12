# Capability hygiene (`skills`)

Start from `skills`, `standing_context` and `by_active_skill` in the digest, plus `skill-doctor.md` in the evidence folder for listing cost, uses and last use.

| Check | Report when | Common false alarm |
|---|---|---|
| `unused` | No use in the available history, and it has a standing cost or causes wrong picks | New, seasonal or emergency capabilities; use from another machine or app |
| `overlap` | Two capabilities would answer the same request and the wrong one has a cost | A narrow version beside a general one with clear descriptions |
| `global-scope` | A user-level skill, plugin or server serves one project only | Personal utilities used everywhere |
| `listing-cost` | Descriptions are long enough to matter in total, or `/skill-doctor` or `/context` shows truncation | Long descriptions that are needed to trigger correctly |
| `broken-capability` | Broken link, missing script, failing server, or two skills with one name | Servers that only need a sign-in |

What costs context in every session: skill names and descriptions, agent descriptions, MCP server instructions, and any tools not deferred. What does not: a skill's body, deferred tool definitions (names only), and skills with `disable-model-invocation: true`.

So an unused skill usually costs tens of tokens, not thousands. State the real number. A plugin or connector with long server instructions often matters more than twenty small skills.

Skills inside third-party project folders load only there. Do not count them as global clutter.

Reversible options, lightest first: shorten the description, set `disable-model-invocation: true`, `skillOverrides` (`name-only`, `user-invocable-only`, `off`), disable the plugin, move it to the project that uses it.
