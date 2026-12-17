# constantins-skills

Claude Code skills by [Constantin Gonzalez](https://constantin.glez.de). A
marketplace, so they update themselves once installed.

## Install

Add the marketplace once, then enable only the plugins you want:

```
/plugin marketplace add zalez/constantins-skills
/plugin install agent-config-hygiene@constantins-skills
/plugin install prompting@constantins-skills
/plugin install decision-velocity@constantins-skills
/plugin install coding-workflow@constantins-skills
/plugin install eisenhower-triage@constantins-skills
```

Plugins are grouped by theme rather than shipped as one bundle, because
Claude Code's `skillOverrides` setting cannot disable individual **plugin**
skills — only whole plugins. Small plugins keep the choice yours.

## Plugins

### agent-config-hygiene

Three skills for the layer that loads into every session and never complains when
it goes wrong.

`/doctor`, Claude Code's built-in checkup, asks whether your config is **used**.
These ask different questions:

| Skill | Question | Invocation |
|---|---|---|
| `consolidating-skill-systems` | Who **owns** each job, when several skill sets claim it? | you type it |
| `verifying-config-references` | Is what the config asserts still **true**? | fires on its own |
| `onboarding-repo-to-cloud` | Does it **reach** a session in the cloud? | you type it |

**consolidating-skill-systems** — you installed two or more skill sets. Each is
good. Together they fight: three claim "this is broken", two claim "help me think
this through", and which one fires depends on whose description matched rather
than which is best.

The instinct is to merge them into one curated set. Don't — merging means forking
upstreams you do not control, and the fork rots on every release. This skill
routes instead: eight steps from inventory to a routing block in a file you own,
with the contested calls put to you rather than guessed. Its prime directive is
the whole design: **express every decision in a file you own**, so every vendor
keeps auto-updating. `EXAMPLE.md` is a real run across three systems.

Run it when the sets change, not weekly.

**verifying-config-references** — config makes assertions: *this tool exists*,
*these are the skills*. When the world moves and the assertion doesn't, the
config keeps making it, silently, every session. Two classes, both of which
actively mislead rather than merely sit there:

- **Phantom** — instructions naming a tool that isn't installed. A whole imported
  file of guidance for something uninstalled months ago still loads every
  session, and nothing complains, because the *file* exists.
- **Drifted** — a list of names that no longer matches what it enumerates. A
  rename produces total drift in one stroke.

Neither is covered by `/doctor` or the other config cleaners. Everything they
*do* cover — unused extensions, slow hooks, invalid settings, installation
health — this skill deliberately leaves to them.

It ships with a regression test. Build the fixture, run the skill against it, and
compare against `EXPECTED.md` — but write down what you expect *before* reading
that file:

```bash
./agent-config-hygiene/skills/verifying-config-references/test/build-fixture.sh /tmp/fixture
```

The fixture holds two real findings and four traps. The traps are the point: the
most common failure is flagging every *name* in the config instead of every
*dependency*.

**onboarding-repo-to-cloud** — a cloud session sees only the repo. Your personal
skills, plugins and user-level `CLAUDE.md` stay on the laptop, and nothing tells
you they are missing. Run this on the laptop, in a project you want to continue
in the cloud or are about to start:

1. It looks at the repo, your setup, and how often you really use each skill.
2. It recommends a starting mix of skills (a few from the web included) and
   blocks of your own `CLAUDE.md`, each with a reason. You answer "yes, but not
   3 and 7".
3. It writes the result to a branch.

The first mix only has to be a good start. It leaves a short upkeep block in the
repo: sessions note which skill was missing, in the way or broken in the cloud,
and tell you when a review is due. Run the skill again and it proposes what to
add, update or remove.

To count skill use it reads your past conversations with a script that prints
only skill names, counts and dates. Claude sees those, not the conversations.

### prompting

**delegation-brief-builder** — turns rough ideas into well-structured prompts,
built on one insight: effective delegation transfers **intent, not
instructions**. Tell the AI what success looks like and why it matters, rather
than what steps to take. Detects whether a task needs a quick Intent Prompt or a
full Delegation Brief, then builds it through conversation. The output is
portable — copy-paste ready for any AI tool.

Background: [How to stop engineering prompts and start
delegating](https://constantin.glez.de/posts/2026-02-17-how-to-stop-engineering-prompts-and-start-delegating/).

### decision-velocity

**one-way-two-way-doors** — an agent that stops to ask before every routine,
reversible step (commit, push a branch, open a PR, start the next task of a plan
you already approved) makes you the bottleneck. This skill applies the one-way /
two-way door split from Amazon's 2015 shareholder letter: walk through the doors
the agent can undo alone, and bring you only the ones it cannot.

Every action gets one of six verdicts:

| Verdict | What the agent does |
|---|---|
| `walk` | Two-way door, gates green: does it, writes the undo line first, logs it. |
| `convert` | One-way door with a reversible route (branch, draft PR, dry run): takes that route, then walks. |
| `check` | Reversibility unknown: one read-only step to find out, then decides. |
| `ask` | One-way door: parks it, finishes the rest, brings one brief with a recommendation. |
| `ask-intent` | The question is what you want, not what undo costs: asks you. |
| `human-step` | Only you can do it (sign-in, secret entry): requests it early, keeps working. |

It does nothing until you authorise it. Quick start:

```
/plugin marketplace add zalez/constantins-skills
/plugin install decision-velocity@constantins-skills
/decision-velocity:setting-up-doors
```

The last line is the typed setup: it shows the exact text it would add to your
instructions and writes it only after you say yes. What it changes, the modes
and the safety model are in [the plugin's manual](decision-velocity/README.md).

### coding-workflow

Two skills for work that takes more than one step. The first writes the plan, the
second carries it out.

**writing-plans** — a plan records the decisions an implementer cannot make alone:
which files, which names and signatures, which exact values, which test proves each
task, and how risky each task is. It leaves out the code itself. A plan longer than
the code it describes gets that code written twice.

**subagent-driven-development** — runs such a plan. A fresh subagent implements each
task, and the review depends on the task's risk: none for a docs change, the most
capable model for money, data or security. One independent reviewer then reads the
whole change. Claude decides open questions itself and lists those decisions at the
end, each with what it costs if it was wrong. A progress file lets it continue after
a compaction.

Both are shortened versions of the skills of the same name in
[superpowers](https://github.com/obra/superpowers) by Jesse Vincent and its fork
[superpowers-extended-cc](https://github.com/pcvelz/superpowers). If you have
superpowers installed, the two sets claim the same jobs: turn one of them off.

### eisenhower-triage

A backlog only grows. Nobody closes an issue that might matter someday, so after a
year the list is long and nobody can say what to do next. And the request that
fixes it ("go through the open issues and tell me what matters") gets typed again
in every repo.

**eisenhower-triage** — one run rates every open issue of a GitHub repo twice:
how bad would it be never to do it (importance), and what does each week of
waiting cost (urgency). It suggests a milestone for each issue, recommends closing
what is neither important nor urgent, and shows you the result. A small script
reads and writes GitHub through `gh api`; Claude does the judging.

What sets it apart from a priority label: **urgent needs proof**, either a date or
a named cost per week. "Nothing is urgent" is a normal result. And the issues that
are neither important nor urgent get a recommendation to close, each with a reason
and a condition for reopening, because that is where a backlog shrinks.

Two views of the same ratings, shown here as `show` prints them for an invented
repo `acme/garden`. The matrix is the default:

```markdown
# Matrix on acme/garden

## Now
- (none)

## Next
- #4 CSV import · M · M1 · Basics · agent · every later import needs it
- #7 Sync resumes after sleep · S · M1 · Basics · agent · lost edits
- #9 Shared lists · M · M2 · Sharing · agent · asked for most

## Planned
- #12 Invite by link · S · M2 · Sharing · waiting for #9 · follows shared lists
- #3 Offline mode · L · M2 · Sharing · agent · helps on trains
- #11 Setup guide · S · Docs · agent · new users get stuck

## Quick
- (none)

## Neither
- #2 Print view in dark mode · S · no milestone · agent · dark mode users print rarely · close: no request in ten months · reopen when: a user asks

## Done
- (none)
```

The story map, on request, puts the stages (milestones) side by side from left to
right, themes after them, and hangs the issues below them, one row per quadrant:

| | M1 · Basics | M2 · Sharing | Theme: Docs | No milestone |
| --- | --- | --- | --- | --- |
| Now |  |  |  |  |
| Planned | #4 CSV import (M)<br>#7 Sync resumes after sleep (S) | #9 Shared lists (M)<br>#12 Invite by link (S)<br>#3 Offline mode (L) | #11 Setup guide (S) |  |
| Quick |  |  |  |  |
| Neither |  |  |  | #2 Print view in dark mode (S) → close |

How it stays safe:

- Nothing is written before you say yes. You see the list of changes first, and
  can answer "yes, but not 12".
- What is written is exactly the list you approved. If the list itself changed,
  nothing is written. An issue that changed on GitHub since the look is skipped
  and reported; the rest of the list is written.
- Each write prints the line that undoes it, and saves it in an undo file.

Its memory is one comment per issue, holding the ratings and the reasons. In a
public repo those reasons are public: the skill says so before it asks. Later runs
only rate what is new or changed; a label you change by hand counts as a
correction and wins.

Needs Python 3.9 or newer and a signed-in `gh`. Without push access it shows the
views and changes nothing.

## Why some skills are typed and the others fire on their own

Invocation choice follows **frequency**, with one exception.

`verifying-config-references`, `delegation-brief-builder`, `one-way-two-way-doors`,
`writing-plans` and `subagent-driven-development` are model-invoked: each fires on
situations you wouldn't think to name. They pay their description in context in every
session for that.

`eisenhower-triage` fires on its own for a different reason: people ask for it in
their own words ("what should I work on next in this repo?"), not by command name.

`consolidating-skill-systems` is user-invoked (`disable-model-invocation: true`):
a once-a-year exercise you arrive at deliberately. It costs **zero** context and
spends your memory instead — which is what this README is for.

One consequence: `disable-model-invocation` is Claude Code-only and isn't in the
[Agent Skills](https://agentskills.io) spec, so that skill can't be packaged as a
`.skill` file or uploaded to claude.ai. Dropping the line would make it portable,
at the cost of paying its description in every session forever. For a
once-a-year skill, the gate is the better trade.

`onboarding-repo-to-cloud` is user-invoked for the same reason: you run it when a
project moves to the cloud, and when the repo says a review is due.

`setting-up-doors` is user-invoked for a different reason: it writes authority
into your instructions, so only you should start it, however often you need it.
It stays Claude Code-only: here the gate is the point.

## Status

`onboarding-repo-to-cloud` has onboarded two of its author's projects in December
2026. The first cloud session in one of them needed three manual fixes. After a second
run of the skill, a fresh session passed every check without any. How its upkeep block
behaves over weeks of work is unknown.

The other two `agent-config-hygiene` skills have been run against real configuration —
the consolidation skill produced the setup described in its `EXAMPLE.md`, and the
verification skill was tested twice against purpose-built fixtures, the second of
which ships as its regression test.

Neither has been run by anyone other than its author, on any configuration other
than the one it was written against. The phrasing aims to be harness-neutral —
"the highest-priority always-loaded instruction file your harness reads" rather
than `CLAUDE.md` — but that has never met a setup shaped differently. Reports of
where it breaks are the most useful thing you can send.

`delegation-brief-builder` has been in use since February 2026 and was previously
published as a standalone `.skill` download.

`decision-velocity` is new. Its scenario test passes, but it has not yet been used
across many projects. Expect the wording to keep moving once it meets real work.

`coding-workflow` has been in use since October 2026 in more than a dozen of its
author's projects, but by nobody else yet. It names the models `opus` and `sonnet`
for its subagents.

`eisenhower-triage` is new. In December 2026 it rated two of its author's repos with 14
open issues each and wrote its list to one of them; a second run there found nothing
left to change. Nobody else has used it yet, so expect the wording and the rating rules
to move.

## License

[BSD 3-Clause](LICENSE), except `coding-workflow`: its two skills are under the MIT
license, with the original author's notice in each skill's `LICENSE` file.
