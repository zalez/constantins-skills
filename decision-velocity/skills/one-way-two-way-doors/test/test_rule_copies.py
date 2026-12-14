"""The plugin README and the onboarding plan quote the rule files and the notices: keep the copies equal.

The rule files in setting-up-doors/rules/ are the only source of the rule text.
The README shows each one in a fenced block marked by an HTML comment on the
line before the fence (<!-- rule:active --> or <!-- rule:observe -->); the
active block is rendered with the default spend threshold, EUR 10. The
onboarding plan quotes observe.md in a ```markdown block that starts with its
heading.
"""
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
README = PLUGIN / "README.md"
RULES = PLUGIN / "skills" / "setting-up-doors" / "rules"
DOORS_SKILL = PLUGIN / "skills" / "one-way-two-way-doors" / "SKILL.md"
SETUP_SKILL = PLUGIN / "skills" / "setting-up-doors" / "SKILL.md"
PLAN = PLUGIN.parent / "docs" / "superpowers" / "plans" / "2026-12-14-decision-velocity-onboarding.md"
DEFAULT_SPEND = "€10"
VERSION = re.compile(r"Current rule version: (\d+)\.")
HEADING = re.compile(r"^# Decisions — one-way and two-way doors \(decision-velocity rule v(\d+), (active|observe)\)$")
NOTICE_START = "> **decision-velocity is installed but not set up.**"
DECLINE_DETECT = "decision-velocity: not authorised"
DECLINE_LINE = "decision-velocity: not authorised (declined <YYYY-MM-DD>)"
STALE_START = "Your decision-velocity rule is older than the plugin's"


def rendered_rule(*, mode: str) -> str:
    text = (RULES / f"{mode}.md").read_text()
    return text.replace("{{SPEND}}", DEFAULT_SPEND) if mode == "active" else text


def readme_block(*, readme: str, mode: str) -> str:
    """The fenced block after the line <!-- rule:<mode> -->; fails unless there is exactly one."""
    lines = readme.splitlines()
    marker = f"<!-- rule:{mode} -->"
    found = [i for i, line in enumerate(lines) if line.strip() == marker]
    if len(found) != 1:
        raise AssertionError(f"README has {len(found)} '{marker}' markers, expected 1")
    start = found[0] + 1
    if start >= len(lines) or lines[start] != "```markdown":
        raise AssertionError(f"the line after '{marker}' is not ```markdown")
    for end in range(start + 1, len(lines)):
        if lines[end] == "```":
            return "\n".join(lines[start + 1:end]) + "\n"
    raise AssertionError(f"the block after '{marker}' has no closing fence")


def skill_version(*, path: Path) -> str:
    match = VERSION.search(path.read_text())
    if not match:
        raise AssertionError(f"{path.name} names no 'Current rule version: N.'")
    return match.group(1)


class RuleCopiesTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(README.is_file(), f"{README} does not exist")
        self.readme = README.read_text()
        self.skill = DOORS_SKILL.read_text()

    def test_rule_blocks_equal_rule_files(self):
        for mode in ("active", "observe"):
            with self.subTest(mode=mode):
                self.assertEqual(readme_block(readme=self.readme, mode=mode), rendered_rule(mode=mode))

    def test_rule_headings_carry_the_current_version(self):
        current = skill_version(path=DOORS_SKILL)
        self.assertEqual(skill_version(path=SETUP_SKILL), current, "the two skills name different rule versions")
        for mode in ("active", "observe"):
            with self.subTest(mode=mode):
                first = (RULES / f"{mode}.md").read_text().splitlines()[0]
                match = HEADING.match(first)
                self.assertIsNotNone(match, f"{mode}.md heading is malformed: {first}")
                self.assertEqual(match.group(2), mode)
                self.assertEqual(match.group(1), current, f"{mode}.md is v{match.group(1)}, SKILL.md says v{current}")

    @unittest.skipUnless(PLAN.is_file(), "the onboarding plan is not shipped with the plugin")
    def test_plan_observe_block_equals_rule_file(self):
        heading = (RULES / "observe.md").read_text().splitlines()[0]
        lines = PLAN.read_text().splitlines()
        starts = [i for i in range(len(lines) - 1) if lines[i] == "```markdown" and lines[i + 1] == heading]
        self.assertEqual(len(starts), 1, f"the plan quotes observe.md {len(starts)} times, expected 1")
        end = lines.index("```", starts[0] + 1)
        self.assertEqual("\n".join(lines[starts[0] + 1:end]) + "\n", rendered_rule(mode="observe"))

    def test_quoted_notice_equals_skill(self):
        want = [line for line in self.skill.splitlines() if line.startswith(NOTICE_START)]
        self.assertEqual(len(want), 1, "SKILL.md must hold the notice on one line")
        self.assertEqual(self.readme.splitlines().count(want[0]), 1, "README must quote the notice exactly once")
        for line in self.readme.splitlines():
            if "installed but not set up." in line and line.lstrip().startswith(">"):
                self.assertEqual(line, want[0])

    def test_quoted_stale_notice_equals_skill(self):
        want = re.findall(r"`(" + re.escape(STALE_START) + r"[^`]*)`", self.skill)
        self.assertEqual(len(want), 1, "SKILL.md must hold the stale notice once, in backticks")
        self.assertEqual(self.readme.count(f"`{want[0]}`"), 1, "README must quote the stale notice exactly once")
        for quoted in re.findall(r"`(" + re.escape(STALE_START) + r"[^`]*)`", self.readme):
            self.assertEqual(quoted, want[0])

    def test_detection_strings_match_headings_and_decline_line(self):
        section = self.skill.split("## Setup state", 1)[1].split("\n## ", 1)[0]
        current = skill_version(path=DOORS_SKILL)
        for mode in ("active", "observe"):
            with self.subTest(mode=mode):
                detect = f"decision-velocity rule v<N>, {mode}"
                self.assertIn(f"`{detect}`", section, f"Setup state does not detect `{detect}`")
                heading = (RULES / f"{mode}.md").read_text().splitlines()[0]
                self.assertIn(detect.replace("<N>", current), heading, f"{mode}.md heading does not match `{detect}`")
        self.assertIn(f"`{DECLINE_DETECT}`", section, f"Setup state does not detect `{DECLINE_DETECT}`")
        decline = re.findall(r"`(decision-velocity: not authorised[^`]*)`", SETUP_SKILL.read_text())
        self.assertTrue(decline, "the setup skill names no decline line")
        for line in decline:
            self.assertTrue(line.startswith(DECLINE_DETECT + " (declined "), f"decline line does not match: {line}")

    def test_decline_line_is_exact(self):
        self.assertIn(f"`{DECLINE_LINE}`", SETUP_SKILL.read_text(), "the setup skill's decline line is not exact")
        self.assertIn(DECLINE_LINE, self.readme, "the README does not quote the decline line exactly")


if __name__ == "__main__":
    unittest.main()
