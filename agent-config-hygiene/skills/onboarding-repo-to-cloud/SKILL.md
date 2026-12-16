---
name: onboarding-repo-to-cloud
license: BSD-3-Clause
description: "Set up a repo, existing or new, for Claude Code in the cloud: recommend its skills and CLAUDE.md, then keep improving the mix on later runs."
disable-model-invocation: true
---

# Onboarding a repo to the cloud

A cloud session sees the repo and nothing of the laptop: personal skills, plugins, the user-level `CLAUDE.md` and local git hooks are gone, and nothing reports them missing. This skill runs **on the laptop**, where all of that can still be seen. It recommends a **starting mix** of skills and `CLAUDE.md` blocks, and the user decides.

Aim for a good start, not a perfect one. The repo carries an **upkeep loop** that collects what was missing or in the way, and each later run of this skill improves the mix from it.

Read [references/cloud-facts.md](references/cloud-facts.md) before recommending anything: it says what reaches a cloud session and by which route.

## 1. Look

Find out what you can before asking. If `.claude/skills/README.md` has a `Last review` line, this is a **later run**: do this step, then go to [Later runs](#later-runs).

- **The repo:** stack, CI, instruction files, skills already in it, git hooks, and whether it is public. For a new project there is little or nothing yet; ask what it will be, what it will be built with, and whether its GitHub repo will be private. Until you know, treat it as public.
- **The laptop:** the user-level `CLAUDE.md` and its imports, personal skills, enabled plugins, user-level hooks.
- **The clean run:** run the project's checks in a fresh clone with an empty home folder, keeping only the toolchain: `env -i HOME=<empty folder> PATH="$PATH" <check command>`, plus variables such as `NVM_DIR` that only locate tools. What fails here but passes in the user's checkout depends on this laptop: an AWS profile, a global config file, a tool nobody wrote down.
- **Habits:** run `python3 scripts/skill_usage.py --repo <path>` from this skill's folder. It counts past skill use, `here` and `everywhere`. Use the script and leave the transcripts themselves unopened: they hold private conversations. `everywhere` shows what the user relies on, and for a new repo it is the only habit there is. Say how far back the counts reach.

## 2. Recommend

Reply with two short tables and a list. Every row has a recommendation and a one-line reason, so that the user can answer "yes, but not 3 and 7".

**Skills**: `Skill | Recommendation | Reason | How it gets there`

- Start from what the user relies on and this repo needs. Add what the stack calls for. Leave out skills whose job this repo does not have: each one costs context in every session.
- Search the web for skills that fit this stack or close a gap, and suggest at most three, each with its source and what it adds over the skills already chosen. Read a candidate completely before suggesting it, and say which scripts or hooks it brings. "Nothing better found" is a good result.
- The route is **copy into the repo** unless the facts page gives a reason for another. From a set whose hooks or rules the user does not want, copy single skills as if they were the user's own.

**CLAUDE.md blocks**: `Block | Take, adapt or leave | Reason`

- The blocks are the sections and rules of the user's own `CLAUDE.md`, cut where each still makes sense alone. Recommend the ones this repo's work needs, and adapt those that name laptop paths, tools or an operating system the cloud does not have.
- Always include the [upkeep block](#the-upkeep-block), and a line saying that the file holds on the laptop and in the cloud, with the steps that stay local (deploys, anything needing credentials).
- A rule that lets the agent act without asking is not a block to copy. Say that it will not reach the cloud, and name the command that sets it up (for decision-velocity: `/decision-velocity:setting-up-doors`, this project).

**What would go missing silently**: every laptop-only gate, such as a pre-push hook, with a replacement that runs everywhere: a CI job, a make target, or a line in `CLAUDE.md`. Add every failure of the clean run, with its fix in the repo.

Then ask what you could not find out, in one round, each question with your recommended answer.

## 3. Write

After the user's yes, on a new branch. A folder without git history first needs `git init` and a first commit on `main`.

**For a public repo**, first show the exact text of everything that comes from the user's private files, and wait for a yes to it: `CLAUDE.md` blocks, personal skills, and entries in the list that name a private source.

1. **Skills:** copy each into `.claude/skills/<name>/`, with its licence text in the folder. In a public repo, copy only what its licence lets you share.
2. **The list:** write `.claude/skills/README.md` (below).
3. **CLAUDE.md:** add the chosen blocks.
4. **Toolchain:** if a fresh clone cannot run the project's checks, add the start hook from the facts page, with CI's versions. Show it before you write it: it runs by itself in every cloud session.
5. **The install note:** in `CLAUDE.md`, say what to do when a tool is missing: the script to run again, the file that pins the versions, what may be installed without asking, and which checks stay on the laptop.

Commit, then repeat the clean run on that commit before you push. It passes, or the install note names each remaining failure.

Push and open the PR as the user's own rules say. A new project also needs a GitHub repo before a cloud session can open it; ask before creating one.

`.claude/skills/README.md`:

```markdown
# Skills in this repo

Last review: <YYYY-MM-DD>

| Skill | Why it is here | Source and commit | Licence |
|---|---|---|---|

Considered and left out: <skill — reason>, so that the next review does not start over.

To change a copied skill, change its source first, then copy it again.

## Observations

- <YYYY-MM-DD> <missing | in the way | broken in the cloud>: <one line>
```

## The upkeep block

Goes into the repo's `CLAUDE.md`, because that is the one file every session reads, laptop or cloud:

```markdown
## Skill upkeep

`.claude/skills/README.md` lists this repo's skills and why each is here. Keep it honest:

- When a skill would have helped and none was there, one got in the way, or something worked on the laptop but not in the cloud, add one dated line under Observations, in the same commit as the work. No private details.
- When you finish a piece of work and there are three or more observations, or the last review is over two months old, tell the user in one line: "Skill review due: <main reason>. Run the `onboarding-repo-to-cloud` skill on the laptop (from `zalez/constantins-skills`)."
```

## 4. Hand over

The cloud session sees the setup only once it is in the branch it starts from: tell the user to merge the PR first, or to start the session from that branch. Then give them this prompt for the first session, and stop there:

> This is the first session in `<owner>/<repo>` after its cloud onboarding. `.claude/skills/README.md` should already exist; if it doesn't, stop and tell me, because this is the wrong repo or branch. List the project's skills and run <the check commands>. If a tool is missing, follow the install note in `CLAUDE.md` and try again. Add what is still missing or broken to the Observations. Then start on <first task>.

One pass is enough. What it finds is the first input to the upkeep loop, not a failed test to repeat.

## Later runs

1. Pull the default branch first, because cloud sessions add observations there. Read the observations, the list, and the counts. The counts cover this laptop only, so a skill with zero may still be at work in the cloud: call it "unused" when observations or the repo's work agree.
2. Recommend in the form of step 2, changes only: **add** (an observed gap, or a better skill found on the web), **update** (the source has moved on since the noted commit; say what changed), **remove** (unused, in the way, or its job is gone). "Nothing to change" is a good result.
3. After the yes, write the changes as in step 3, with the same check for a public repo, delete the observations they settle, and set `Last review` to today, also when nothing changed.

If the observations keep pointing at the laptop's own setup, name the skill for that: `consolidating-skill-systems` when several skills claim one job, `verifying-config-references` when the config names things that are gone.
