# Installing one-way-two-way-doors

The skill only takes effect once you authorise it. The standing rule below is that authorisation. Add it to your `~/.claude/CLAUDE.md` yourself, or let an agent apply it only after you have read the exact text and said yes. The same holds for two-way entries in a project's `## Doors` section. An agent must never add or widen either on its own.

## 1. Install the plugin

```text
/plugin marketplace add zalez/constantins-skills
/plugin install decision-velocity@constantins-skills
```

## 2. Paste the standing rule into `~/.claude/CLAUDE.md`

```markdown
# Decisions — one-way and two-way doors

- **Standing authorisation.** In repos I own, walk through two-way doors without asking me: commit, push a working branch (one you created, or the PR branch I put you on), open or update a PR, merge once CI has run green with the required review passed, start the next task of a plan I approved, run read-only checks, open issues. Do it, then report it in the door log.
- **Finish the step.** In repos I own, a change is not done while it sits uncommitted. Once its gates are green, commit your own changes from this session, staged by name (on a new branch when you are on the default branch), push that branch and open the PR in that same repo (from a fork, a PR to the upstream goes to other people: ask), then report each action with its undo in the door log. Not when I asked only to look, explore or show options, or told you to hold off; and never push a secret or private detail to a remote others can read. Don't end a turn on work you could have walked through.
- **Before you ask me for a go-ahead, classify the door** (skill `one-way-two-way-doors`). Ask only for one-way doors, questions about what I want, and steps only I can perform.
- **One-way doors need me:** anything you cannot undo alone, in this session, without loss or exposure; a push, tag or merge that triggers a release or publish, or a deploy that migrates data or cannot be rolled back in one command; new spend above €10/month (or above €10 one-off); anything a project's `## Doors` section lists as one-way.
- **Don't halt on a one-way door.** Park it, finish what doesn't depend on it, then bring me one brief.
- This widens nothing the harness enforces (permission prompts, tool refusals, safety rules); it is my standing request to commit, push and open PRs as described above.
```

## Optional: declare a project's doors

A project can move actions in either direction by adding a `## Doors` section to its `CLAUDE.md` or `AGENTS.md`. In your own projects it wins over the skill's defaults; a project you do not own can only narrow them. One line per entry, with its reason:

```markdown
## Doors

One-way here:
- Merging to main — merging to main deploys to live DNS.

Two-way here:
- Pushing to main — pushing to main deploys to staging only.
```
