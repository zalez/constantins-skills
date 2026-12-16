# Repo-to-cloud onboarding — Implementation Plan

Rewritten on 2026-12-16 to a smaller scope; the first version is in the git history.

**Goal:** A user who works with Claude Code on the laptop moves a project, existing or new, to Claude Code in the cloud, with a well-reasoned starting mix of skills and `CLAUDE.md` blocks that keeps improving as the work goes on.

**Architecture:** One typed skill, `onboarding-repo-to-cloud`, in the plugin `agent-config-hygiene`: look, recommend, write, hand over. A small script counts past skill use. A facts page says what reaches a cloud session. The skill leaves an upkeep loop in the repo, and later runs of the same skill act on it.

**Spec:** Issue zalez/constantins-skills#1, as changed by the decisions below.

## Global Constraints

- Runs on the laptop, writes only into the target repo, on a branch, after the user's yes.
- Uncertainty is settled by asking the user, with a recommendation; not by more machinery.
- Transcripts are read by the script, not by the model: names, counts and dates only.
- Public repo: no names of private repos, no personal details, no transcript content, in any file, commit, PR or issue. Neutral terms. Licence `BSD-3-Clause`.

## User Decisions

- The worked material comes from a private repo where this was done by hand; a second private repo is the first real use. Neither is named here.
- Copying a skill into the repo is the default route; whole plugins through the claude.ai account; the setup script only for a plugin's hooks.
- One skill, bounded to the repo.
- 2026-12-16: slimmer scope. New projects are in scope. Skill use is counted across all projects, as the signal for what the user relies on. Web suggestions are part of every run, not only for named gaps.
- 2026-12-16: proving is one light pass by the first cloud session. What it finds feeds the upkeep loop; there is no adversarial test loop.
- 2026-12-16: continuous improvement is part of this skill. If it grows, it becomes a skill of its own.

Small decisions (mine, change them if you disagree):

- The upkeep loop is text in the repo, not a hook or a schedule: a block in `CLAUDE.md`, and observations in `.claude/skills/README.md`. It works on the laptop and in the cloud, and costs nothing when nothing happens.
- The notice appears at three open observations, or two months after the last review.
- `CLAUDE.md` blocks are cut from the user's own file on each run. No block library is shipped: it would be a second copy to keep current.
- A web search suggests at most three skills per run.

Dropped from the first version: tree hashes and the drift command, the survey of repo and laptop by script, the separate mix rulebook, the hook and notice templates, the paid sandbox cases, the review after every task.

## Tasks

- [x] **Script.** `scripts/skill_usage.py [--repo PATH] [--claude-home PATH]` prints counts `here` and `everywhere`, the number of projects, and the last date per skill. Verify: `python3 -m unittest` in `test/` passes on current Python and on the Mac's system Python.
- [x] **Cloud facts.** `references/cloud-facts.md`, each fact checked against the docs page itself.
- [x] **Skill.** `SKILL.md`, under 120 lines.
- [x] **README, manifests.** Plugin version `0.2.0`.
- [x] **One independent review** of the whole change, then the PR.
- [ ] **First real use**, with the user: the second repo gets its starting mix, and its first cloud session runs the hand-over prompt. What was awkward becomes edits to the skill.
