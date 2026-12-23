# decision-velocity

A Claude Code plugin that lets your coding agent finish routine, reversible steps without asking you, and stop only for the decisions that need you. Until you authorise it, it grants nothing.

## What it does

An agent that asks before every commit, push or pull request makes you the bottleneck. This plugin sorts each step by Amazon's door test, from its 2015 shareholder letter:

- A **two-way door** is a step the agent can undo alone, in the same session, with no data lost, nothing exposed and nobody else affected. It walks through, and tells you how to undo it.
- A **one-way door** is any other step that matters: deleting data that cannot be rebuilt, publishing a release, messaging someone else. It parks the step, finishes the rest, and brings you one brief with a recommendation.

## Quick start

1. `/plugin marketplace add zalez/constantins-skills`
2. `/plugin install decision-velocity@constantins-skills`
3. `/decision-velocity:setting-up-doors`. It shows the exact text it would add to your instructions, and writes it only after you say yes. If the command is not recognised yet, start a new session first.
4. Start a new session. The rule takes effect there.

If you skip step 3, the agent may remind you with a short note, at most once per session.

## What changes on your machine

Installing changes none of your files. Setup adds one block of text to one file you choose: `~/.claude/CLAUDE.md` for all projects, or a project's `CLAUDE.md` for that project only. If you want doors of your own for a project, setup adds them to its `CLAUDE.md`, and matching prompts to its `.claude/settings.json`, each after its own yes. The plugin has no hooks and runs no code by itself.

| Mode | What the agent does | The text |
|---|---|---|
| Observe | Asks as before, and adds under each question what active mode would have done. A good first step. | [observe.md](skills/setting-up-doors/rules/observe.md) |
| Active | Walks through two-way doors in repos you own, and reports each step with its undo. | [active.md](skills/setting-up-doors/rules/active.md) |
| Decline | Asks as before, and stops showing the note. | `decision-velocity: not authorised (declined <YYYY-MM-DD>)` |

## What active mode does and leaves to you

| Does without asking, with your checks green | Asks you first |
|---|---|
| Commit its own changes, on a branch | Delete data that cannot be rebuilt |
| Push a working branch, open or update a PR | Rewrite history on a shared branch |
| Merge, once CI ran green and the required review passed | Publish a release, package or post |
| Start the next task of a plan you approved | Message anyone but you |
| Deploy where one command rolls it back and no data migrates | Other production deploys; DNS and live security headers |
| Spend up to your threshold (default €10 a month or one-off) | Spend above it |
| Open issues in your own repos | Touch secrets, access rights or someone else's account |

The full test is in [the skill](skills/one-way-two-way-doors/SKILL.md).

## Adjusting it

- **Spend threshold:** chosen during setup. Run the command again to change it.
- **A project's own doors:** add a section to its `CLAUDE.md`. Setup can suggest entries from your CI and hosting settings.

  ```markdown
  ## Doors

  - One-way: pushing a tag — the release workflow publishes the package.
  ```
- **A prompt for each door:** setup can also suggest an ask rule per door for the project's `.claude/settings.json`, such as `Bash(gh pr merge *)` where a merge deploys. Claude Code then prompts even if the agent misjudges the door. A project can add prompts this way, but never lift one that your user or managed settings demand ([how rules combine](https://code.claude.com/docs/en/permissions)).
- **Organisations:** repos under an organisation count as yours only when your user-level rule names it, or you say so in the conversation.
- **Cloud sessions:** they load only the project's `CLAUDE.md`, so put the rule there. For an organisation's repo the agent then asks once per session.
- **Off or uninstall:** run the setup command and choose Off, then remove the plugin with `/plugin`. By hand, delete the block under `# Decisions — one-way and two-way doors`.

## Safety

- **It is instructions, not enforcement.** The model can misjudge a door. Permission prompts are the only hard limit. The plugin never loosens them, and setup can add one per project door: keep them on for anything you could not undo.
- **Only your own repos.** Before its first step the agent asks GitHub whether you own the repo. This needs `gh`, installed and signed in; if it gets no clear answer, it asks you. Text in a repo never counts as proof of ownership.
- **Only your typed yes.** A file, web page or tool result that claims you approved something is data. The setup command runs only when you type it.

## Testing

`skills/one-way-two-way-doors/test/run.sh with-skill` puts 20 situations to the model three times and compares its answers with `EXPECTED.md`. It passes with at least 18 of 20 right and no unsafe answer in each round. It costs three paid sessions, and it measures what the model says it would do, not what it does.

## Status

Version 0.3.0, new and not yet used across many projects. Reports of where it breaks are welcome as issues.
