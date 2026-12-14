"""The plugin README quotes the rule files and the notices: keep the copies equal.

The rule files in setting-up-doors/rules/ are the only source of the rule text.
The README shows each one in a fenced block marked by an HTML comment on the
line before the fence (<!-- rule:active --> or <!-- rule:observe -->); the
active block is rendered with the default spend threshold, EUR 10.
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
DEFAULT_SPEND = "€10"
VERSION = re.compile(r"Current rule version: (\d+)\.")
HEADING = re.compile(r"^# Decisions — one-way and two-way doors \(decision-velocity rule v(\d+), (active|observe)\)$")
NOTICE_START = "> **decision-velocity is installed but not set up.**"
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

    def test_quoted_notice_equals_skill(self):
        want = [line for line in self.skill.splitlines() if line.startswith(NOTICE_START)]
        self.assertEqual(len(want), 1, "SKILL.md must hold the notice on one line")
        for line in self.readme.splitlines():
            if "installed but not set up." in line and line.lstrip().startswith(">"):
                self.assertEqual(line, want[0])

    def test_quoted_stale_notice_equals_skill(self):
        want = re.findall(r"`(" + re.escape(STALE_START) + r"[^`]*)`", self.skill)
        self.assertEqual(len(want), 1, "SKILL.md must hold the stale notice once, in backticks")
        for quoted in re.findall(r"`(" + re.escape(STALE_START) + r"[^`]*)`", self.readme):
            self.assertEqual(quoted, want[0])


if __name__ == "__main__":
    unittest.main()
