# Configuration and security hygiene (`config`)

Start from `config` in the digest and `claude-doctor.md` in the evidence folder.

| Check | Report when | Common false alarm |
|---|---|---|
| `install-health` | `claude doctor` reports a problem, or a settings file is not valid JSON | Pending updates |
| `drift` | Settings contradict each other or describe a setup that no longer exists | Local overrides made on purpose |
| `broken-integration` | A configured server or plugin fails, or its command is missing | Servers waiting for a sign-in |
| `permissions` | An allow rule grants arbitrary execution or writes beyond what the work needs | Narrow rules, however many there are |
| `hooks` | A hook is broken, slow, or duplicates another | Security and formatting hooks doing their job |
| `secret-exposure` | A real credential sits in a settings, instruction or skill file | Examples and placeholders. Open the line to tell, and never repeat the value |
| `safeguard-gap` | A clear protection is missing: no deny rule for secrets, bypass mode set as default | Missing rules for risks this workspace does not have |

`broad_allow` lists rules that permit arbitrary commands, such as `Bash(python3 *)`. An interpreter rule is as powerful as `Bash(*)`. Weigh that against how the user works before rating its impact.

For a confirmed credential, report file and line only, rate it high, and recommend rotating it before removing it.

Never recommend removing a safeguard for speed or tokens. If one causes real friction, describe the friction and put the choice in `open_questions`.
