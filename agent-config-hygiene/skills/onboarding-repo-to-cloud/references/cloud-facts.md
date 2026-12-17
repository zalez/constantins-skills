# What reaches a Claude Code cloud session

Checked against the Claude Code docs on 2026-12-16; anything marked *seen* was also observed in a real session. Valid for Anthropic-hosted environments, except where another machine is named. If something here does not match what you see, trust what you see and check the linked page.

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

## The machines

| | Laptop | Anthropic's cloud | The user's own server |
|---|---|---|---|
| `CLAUDE_CODE_REMOTE` | unset | `true` (*seen*) | unset |
| Skills and plugins of the claude.ai account | yes | yes (*seen*) | yes (*seen*) |
| User | normal | root (*seen*) | normal |
| `gh pr`, `gh issue` | work | 403, see below (*seen*) | work (*seen*) |
| Sign-ins such as AWS SSO | yes | no | ask |

Three things that broke checks in the cloud, all *seen* on 2026-12-16:

- **Node:** version 22 is first on `PATH`; 24 is in `/opt/node24/bin`.
- **Root reads every file:** a test that expects "permission denied" after `chmod 0` fails. Let it skip for root.
- **Java prints `Picked up JAVA_TOOL_OPTIONS…` on stderr**, also for `_JAVA_OPTIONS`. A tool that counts stderr lines as errors, such as `html5validator`, fails without a message. Run it with both variables unset.

## Start hook

Only when a fresh clone cannot run the project's checks. One script for every machine: each step skips itself when its work is done, so a set-up laptop only pays for the check. Register it in `.claude/settings.json` under `SessionStart`, matcher `startup|resume`, as `bash "$CLAUDE_PROJECT_DIR/scripts/session_setup.sh"`, or wherever the repo keeps its scripts. An example for a Node project:

```bash
#!/usr/bin/env bash
# Makes a checkout able to run the project's checks. Each step skips itself when its work is done.
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}" || exit 0
say() { echo "Setup: $*"; }  # stdout: Claude sees it

want=24  # better: read it from the file that pins it for CI
if [ "$(node --version 2>/dev/null | cut -d. -f1)" != "v$want" ]; then
  if [ -x "/opt/node$want/bin/node" ]; then  # Anthropic's cloud image
    export PATH="/opt/node$want/bin:$PATH"
    [ -z "${CLAUDE_ENV_FILE:-}" ] || echo "export PATH=\"/opt/node$want/bin:\$PATH\"" >> "$CLAUDE_ENV_FILE"
  else
    say "CI uses Node $want, this machine has $(node --version 2>/dev/null || echo none)."
  fi
fi

if [ ! node_modules/.package-lock.json -nt package-lock.json ]; then
  npm ci >&2 || say "npm ci failed. Run scripts/session_setup.sh again and read its output."
fi
exit 0
```

- Claude sees a start hook's stdout, and never its stderr when the hook exits 0 ([hooks](https://code.claude.com/docs/en/hooks.md#exit-code-0); *seen*: a Node warning on stderr went unnoticed). Progress goes to stderr, and one line to stdout for anything that is missing or failed.
- A script with `set -e` stops at the first failure and never reaches a summary at its end. Print that line from an `EXIT` trap, and let the hook exit 0.
- A `PATH` line written to `CLAUDE_ENV_FILE` holds for the whole session (*seen*: Node 24 came first from the start).
- With uv, use `uv sync --inexact`: it leaves packages installed by hand alone. Where the user's server has `mise`, let the script run `mise install`, with a `mise.toml` that pins CI's versions.
- Install the git hooks here too, if the project has any.
- Keep credentials out of it.
- A session with several repos runs no repo hooks, and neither does a cloud thread in a claude.ai [project](https://code.claude.com/docs/en/claude-projects.md); there, run the script by hand.

## Git and GitHub

- `origin` is the plain GitHub URL, and the session works on its own `claude/…` branch (*seen*). It is told to push that branch and to open a PR only when asked (*seen*). If the user wants a PR every time, the repo's `CLAUDE.md` has to say so, and the session then opens it without asking, through `gh api` (*seen*). Let the file also say who merges: a merge command built on `gh pr` does not work there.
- `gh pr`, `gh issue` and `gh repo view` fail with a 403, because they use GraphQL (*seen*). `gh api repos/<owner>/<repo>/…` works for the session's own repo.
- The proxy refuses branch deletions, and pushes of anything but a branch, such as a tag ([GitHub proxy](https://code.claude.com/docs/en/cloud-environments.md#github-proxy)).
- The machine is Linux: laptop commands in `CLAUDE.md` that only work on macOS need a form that runs on both.
