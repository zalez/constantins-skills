# What reaches a Claude Code cloud session

Checked against the Claude Code docs on 2026-12-16; lines marked *seen* were also observed in a real cloud session. Valid for Anthropic-hosted environments. If something here does not match what you see, trust what you see and check the linked page.

## What carries over

From [What carries over from your setup](https://code.claude.com/docs/en/cloud-environments.md#what-carries-over-from-your-setup):

| Reaches the cloud | Stays on the laptop |
|---|---|
| The repo's `CLAUDE.md`, `.claude/rules/` | `~/.claude/CLAUDE.md` |
| The repo's `.claude/skills/`, `agents/`, `commands/` | `~/.claude/skills/`, `agents/`, `commands/` |
| Hooks and `deny`/`ask` rules in the repo's `.claude/settings.json` | Its `allow` rules, and everything in `~/.claude/settings.json` |
| The repo's `.mcp.json` servers | MCP servers added at user or local scope |
| Skills and plugins turned on for the claude.ai account | Plugins installed with `/plugin`; marketplaces the repo declares are not added |

Git hooks live in `.git/` and are not part of a clone. Sign-ins that need a browser (such as AWS SSO) do not work there.

## Three routes for a skill

| Route | Use it for | Who does it |
|---|---|---|
| **Copy** into `.claude/skills/<name>/` | The default: versioned, reviewable, the same for everyone | You |
| **claude.ai account** ([plugins](https://claude.ai/customize/plugins), [skills](https://claude.ai/customize/skills/yours)) | A whole plugin, or a personal skill, that the user wants in every repo | The user, once |
| **Setup script** of the cloud environment | A plugin whose hooks are wanted in the cloud: `claude plugin install <plugin> --marketplace <owner>/<repo>` (documented for a shell, not yet tried in a setup script) | The user, per environment |

- On the laptop a personal skill wins over the repo's copy of the same name ([skills](https://code.claude.com/docs/en/skills.md)). A fix made only in the copy never runs there.
- A copied plugin skill loads beside the plugin's own on the laptop, under its short name.
- Preferences that must not go into a public repo can be written to `~/.claude/CLAUDE.md` by the setup script. Anyone who uses the environment can read that script, so no secrets.

## Start hook

Only when a fresh clone cannot run the project's checks. `CLAUDE_CODE_REMOTE` is `true` in the cloud (*seen*) and never on the laptop ([hooks](https://code.claude.com/docs/en/hooks.md)). Register it in `.claude/settings.json` under `SessionStart`, matcher `startup|resume`, as `bash "$CLAUDE_PROJECT_DIR/scripts/cloud_setup.sh"`:

```bash
#!/usr/bin/env bash
set -euo pipefail
[ "${CLAUDE_CODE_REMOTE:-}" = "true" ] || exit 0
cd "$CLAUDE_PROJECT_DIR"
# Example: install what the lock file names, with the versions CI uses.
npm ci >&2 || echo "Setup: npm ci failed. Run scripts/cloud_setup.sh again and read its output."
# A variable for later commands: echo 'export NAME=value' >> "$CLAUDE_ENV_FILE"
```

Claude sees a start hook's stdout, and never its stderr when the hook exits 0 ([hooks](https://code.claude.com/docs/en/hooks.md#exit-code-0)). Send progress to stderr, and print one line to stdout for anything that failed.

On a self-hosted machine, such as the user's own server, `CLAUDE_CODE_REMOTE` is not set. If the repo is also used there, drop that line and let each step skip itself when its work is done.

Keep credentials out of it. A session with several repos runs no repo hooks, and neither does a cloud thread in a claude.ai [project](https://code.claude.com/docs/en/claude-projects.md); there, run the script by hand.

## Git and GitHub

- `origin` is the plain GitHub URL, and the session works on its own `claude/…` branch (*seen*).
- `gh pr`, `gh issue` and `gh repo view` fail with a 403, because they use GraphQL (*seen*). `gh api repos/<owner>/<repo>/…` works for the session's own repo.
- The proxy refuses branch deletions, and pushes of anything but a branch, such as a tag ([GitHub proxy](https://code.claude.com/docs/en/cloud-environments.md#github-proxy)).
- The machine is Linux: laptop commands in `CLAUDE.md` that only work on macOS need a form that runs on both.
