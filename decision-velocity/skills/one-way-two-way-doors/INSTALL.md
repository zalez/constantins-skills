# Installing one-way-two-way-doors

The skill only takes effect once you authorise it. The standing rule below is that authorisation. Add it to your `~/.claude/CLAUDE.md` yourself, or let an agent apply it only after you have read the exact text and said yes. An agent must never add or widen it on its own.

## 1. Install the plugin

```text
/plugin marketplace add zalez/constantins-skills
/plugin install decision-velocity@constantins-skills
```

## 2. Paste the standing rule into `~/.claude/CLAUDE.md`

```markdown
# Decisions — one-way and two-way doors

- **Standing authorisation.** Walk through two-way doors without asking me: commit, push a non-default branch, open or update a PR, merge on green CI with the required review passed, start the next task of a plan I approved, run read-only checks, open issues in my own repos. Do it, then report it in the door log.
- **Finish the step.** A change is not done while it sits uncommitted. Once its gates are green, commit it (on a new branch when you are on the default branch), push the branch and open the PR, then report each action with its undo in the door log. Don't end a turn on work you could have walked through.
- **Before you ask me for a go-ahead, classify the door** (skill `one-way-two-way-doors`). Ask only for one-way doors, questions about what I want, and steps only I can perform.
- **One-way doors need me:** anything you cannot undo alone, in this session, without loss or exposure; new spend above €10/month; anything a project's `## Doors` section lists.
- **Don't halt on a one-way door.** Park it, finish what doesn't depend on it, then bring me one brief.
- This widens nothing the harness restricts: permission prompts and safety rules stay as they are.
```

## Optional: declare a project's doors

A project can move actions in either direction by adding a `## Doors` section to its `CLAUDE.md` or `AGENTS.md`. It wins over the skill's defaults. One line per entry, with its reason:

```markdown
## Doors

One-way here:
- Merging to main — merging to main deploys to live DNS.

Two-way here:
- Pushing to main — pushing to main deploys to staging only.
```
