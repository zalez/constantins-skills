"""Synthetic fixtures for `onboard.py survey`: no real transcript is ever read here."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "onboard.py")
CANARY = "CANARY-9f3 secret text"
FIXED_MTIME = 1_700_000_000  # 2023-11-14 UTC


def project_key(path: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def write(path: str, text: str = "", mode: int = 0o644) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(path, mode)


def jsonl(*records) -> str:
    return "".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in records)


def skill_call(name: str, call_id: str, stamp: str = "2026-11-02T10:00:00.000Z") -> dict:
    return {"type": "assistant", "timestamp": stamp, "message": {"role": "assistant", "content": [
        {"type": "text", "text": "Let me use a skill."},
        {"type": "tool_use", "id": call_id, "name": "Skill", "input": {"skill": name, "args": "some args"}},
    ]}}


def typed_skill(name: str, stamp: str = "2026-11-03T10:00:00.000Z") -> dict:
    return {"type": "user", "timestamp": stamp, "message": {"role": "user", "content": "/" + name},
            "invokedSkill": {"name": name, "path": "/somewhere/skills/" + name}}


def hook_context(event: str, stamp: str = "2026-11-04T10:00:00.000Z") -> dict:
    return {"type": "attachment", "timestamp": stamp, "attachment": {
        "type": "hook_additional_context", "hookEvent": event, "hookName": event + ":startup",
        "content": ["extra context"]}}


class Fixture:
    """A temporary repo and Claude home; `run()` calls the survey on them."""

    def __init__(self, test: unittest.TestCase):
        self._tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self._tmp.cleanup)
        self.base = self._tmp.name
        self.repo = os.path.join(self.base, "work", "my.repo")
        self.home = os.path.join(self.base, "home")
        os.makedirs(self.repo)
        os.makedirs(self.home)
        self.key = project_key(os.path.abspath(self.repo))

    def transcript(self, folder: str, name: str, text: str) -> str:
        path = os.path.join(self.home, "projects", folder, name)
        write(path, text)
        return path

    def run(self, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, SCRIPT, "survey", "--repo", self.repo, "--claude-home", self.home, *extra],
            capture_output=True, text=True, check=False)

    def survey(self) -> dict:
        done = self.run()
        if done.returncode != 0:
            raise AssertionError(f"exit {done.returncode}: {done.stderr}")
        return json.loads(done.stdout)


class SurveyUsage(unittest.TestCase):
    def test_survey_counts_skill_uses(self):
        fx = Fixture(self)
        fx.transcript(fx.key, "a.jsonl", jsonl(
            skill_call("grilling", "toolu_1"),
            skill_call("grilling", "toolu_1"),  # the same call written twice counts once
            {"type": "api-request-blob", "message": {"content": [  # never counted
                {"type": "tool_use", "id": "toolu_9", "name": "Skill", "input": {"skill": "grilling"}}]}},
            {"type": "assistant", "attributionSkill": "grilling", "message": {"content": []}},
            typed_skill("x:y"),
        ))
        fx.transcript(fx.key, "b.jsonl", jsonl(
            skill_call("grilling", "toolu_1"),  # ids are distinct per file
            typed_skill("grilling"),
        ))
        usage = fx.survey()["usage"]
        self.assertEqual(usage["skills"], {"grilling": 3, "x:y": 1})
        self.assertEqual((usage["transcript_dirs"], usage["transcripts"], usage["unreadable"]), (1, 2, 0))
        self.assertEqual((usage["oldest"], usage["newest"]), ("2026-11-02", "2026-11-03"))

    def test_survey_counts_hook_events(self):
        fx = Fixture(self)
        fx.transcript(fx.key, "a.jsonl", jsonl(
            hook_context("SessionStart"), hook_context("SessionStart"), hook_context("UserPromptSubmit"),
            hook_context("Not an event!"),
            {"type": "attachment", "attachment": {"type": "other", "hookEvent": "PreToolUse"}},
            {"type": "user", "attachment": {"type": "hook_additional_context", "hookEvent": "Stop"}},
        ))
        self.assertEqual(fx.survey()["usage"]["hook_events"], {"SessionStart": 2, "UserPromptSubmit": 1})

    def test_survey_prints_no_transcript_text(self):
        fx = Fixture(self)
        fx.transcript(fx.key, "a.jsonl", jsonl(
            {"type": "user", "timestamp": "2026-11-01T00:00:00Z", "message": {"role": "user", "content": CANARY}},
            {"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": CANARY}]}},
            skill_call(CANARY, "toolu_2"),
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "toolu_3", "name": "Skill", "input": {"skill": "ok", "args": CANARY}}]}},
            typed_skill(CANARY),
            {"type": "user", "invokedSkill": {"name": "fine", "path": CANARY}},
            {"type": "assistant", "attributionSkill": CANARY, "message": {"content": []}},
            {"type": "attachment", "attachment": {"type": "hook_additional_context", "hookEvent": "Stop",
                                                  "hookName": CANARY, "content": [CANARY]}},
            {"type": "attachment", "attachment": {"type": "hook_additional_context", "hookEvent": CANARY}},
            {"type": "user", "timestamp": CANARY, "message": {"content": "x"}},
            CANARY,  # a broken line
        ))
        write(os.path.join(fx.home, "projects", fx.key, "a", "subagents", "s.jsonl"), jsonl(typed_skill("nested")))
        done = fx.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("CANARY", done.stdout)
        self.assertNotIn("CANARY", done.stderr)
        usage = json.loads(done.stdout)["usage"]
        self.assertEqual(usage["skills"], {"fine": 1, "ok": 1})
        self.assertEqual(usage["hook_events"], {"Stop": 1})
        self.assertEqual(usage["unreadable"], 1)

    def test_survey_includes_worktree_folders(self):
        fx = Fixture(self)
        fx.transcript(fx.key, "a.jsonl", jsonl(typed_skill("one")))
        fx.transcript(fx.key + "--claude-worktrees-feature-1", "b.jsonl", jsonl(typed_skill("two")))
        fx.transcript(fx.key + "-other", "c.jsonl", jsonl(typed_skill("three")))  # another repo
        fx.transcript(fx.key + "--claude-worktrees-x", "notes.txt", "not a transcript")
        usage = fx.survey()["usage"]
        self.assertEqual(usage["skills"], {"one": 1, "two": 1})
        # Three folders match (the third holds no .jsonl); the other repo's folder does not.
        self.assertEqual((usage["transcript_dirs"], usage["transcripts"]), (3, 2))

    def test_survey_survives_broken_lines(self):
        fx = Fixture(self)
        fx.transcript(fx.key, "a.jsonl", jsonl(typed_skill("good"), '{"type": "user", "invokedSkill": {"na', ""))
        usage = fx.survey()["usage"]
        self.assertEqual(usage["unreadable"], 1)
        self.assertEqual(usage["skills"], {"good": 1})
        self.assertEqual(usage["transcripts"], 1)

    def test_survey_counts_unreadable_file_once_and_nothing_else(self):
        fx = Fixture(self)
        path = fx.transcript(fx.key, "a.jsonl", jsonl(typed_skill("hidden")))
        os.chmod(path, 0)
        if os.access(path, os.R_OK):
            self.skipTest("running as a user who can read anything")
        usage = fx.survey()["usage"]
        self.assertEqual((usage["unreadable"], usage["transcripts"], usage["skills"]), (1, 0, {}))

    def test_survey_dates_fall_back_to_mtime(self):
        fx = Fixture(self)
        path = fx.transcript(fx.key, "a.jsonl", jsonl({"type": "user", "invokedSkill": {"name": "a"}}))
        os.utime(path, (FIXED_MTIME, FIXED_MTIME))
        usage = fx.survey()["usage"]
        self.assertEqual((usage["oldest"], usage["newest"]), ("2023-11-14", "2023-11-14"))

    def test_survey_without_projects_folder(self):
        fx = Fixture(self)
        done = fx.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        usage = json.loads(done.stdout)["usage"]
        self.assertEqual(
            {k: usage[k] for k in ("transcript_dirs", "transcripts", "unreadable", "oldest", "newest", "skills",
                                   "hook_events")},
            {"transcript_dirs": 0, "transcripts": 0, "unreadable": 0, "oldest": None, "newest": None,
             "skills": {}, "hook_events": {}})


def git(repo: str, *args: str) -> str:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout


class SurveyWhole(unittest.TestCase):
    def test_survey_matches_expected_json(self):
        fx = Fixture(self)
        repo, home = fx.repo, fx.home
        git(repo, "init", "-q")
        git(repo, "remote", "add", "origin", "https://user:token@example.com/owner/project.git")
        hooks = git(repo, "rev-parse", "--git-path", "hooks").strip()
        hooks = hooks if os.path.isabs(hooks) else os.path.join(repo, hooks)
        write(os.path.join(hooks, "pre-push"), "#!/bin/sh\n", mode=0o755)
        write(os.path.join(hooks, "pre-commit"), "#!/bin/sh\n", mode=0o644)  # not executable
        write(os.path.join(hooks, "commit-msg.sample"), "#!/bin/sh\n", mode=0o755)

        write(os.path.join(repo, "CLAUDE.md"), "Use `grilling` first. Not grillings, nor precode-only.\n")
        write(os.path.join(repo, ".claude", "CLAUDE.md"), "Run tdd:red-green when fixing; local-skill too.\n")
        write(os.path.join(repo, ".claude", "skills", "local-skill", "SKILL.md"), "---\nname: local-skill\n---\n")
        write(os.path.join(repo, ".claude", "skills", "no-skill-file", "README.md"), "")
        write(os.path.join(repo, ".claude", "settings.json"), json.dumps({"hooks": {"SessionStart": [
            {"matcher": "startup", "hooks": [{"type": "command", "command": "bash scripts/setup.sh"}]}]}}))
        write(os.path.join(repo, ".github", "workflows", "test.yml"), "on: push\n")
        write(os.path.join(repo, ".github", "workflows", "lint.yaml"), "on: push\n")
        write(os.path.join(repo, ".pre-commit-config.yaml"), "repos: []\n")
        write(os.path.join(repo, "licence.txt"), "BSD\n")

        write(os.path.join(home, "CLAUDE.md"), "# Me\n@RULES.md\nmail me@example.com\n```\n@FENCED.md\n```\n")
        write(os.path.join(home, "RULES.md"), "See @sub/MORE.md and `@INLINE.md`.\n")
        write(os.path.join(home, "sub", "MORE.md"), "@../RULES.md loops back\n")
        write(os.path.join(home, "FENCED.md"), "")
        write(os.path.join(home, "INLINE.md"), "")
        write(os.path.join(home, "skills", "grilling", "SKILL.md"), "")
        write(os.path.join(home, "skills", "code-only", "SKILL.md"), "")
        plugin_dir = os.path.join(home, "plugins", "cache", "mk", "tdd", "1.0.0")
        write(os.path.join(plugin_dir, "skills", "red-green", "SKILL.md"), "")
        write(os.path.join(home, "plugins", "installed_plugins.json"), json.dumps({"version": 2, "plugins": {
            "tdd@mk": [{"scope": "user", "installPath": plugin_dir}]}}))
        write(os.path.join(home, "settings.json"), json.dumps({
            "enabledPlugins": {"tdd@mk": True, "off@mk": False},
            "hooks": {"Stop": [], "PreToolUse": []}}))

        path = fx.transcript(fx.key, "s1.jsonl", jsonl(
            skill_call("grilling", "toolu_1", stamp="2026-10-01T08:00:00Z"), typed_skill("tdd:red-green")))
        os.utime(path, (FIXED_MTIME, FIXED_MTIME))

        root = os.path.abspath(repo)
        expected = {
            "repo": {
                "root": root,
                "remote": "https://example.com/owner/project.git",
                "instruction_files": ["CLAUDE.md", ".claude/CLAUDE.md"],
                "project_skills": ["local-skill"],
                "workflows": ["lint.yaml", "test.yml"],
                "session_start_hooks": ["bash scripts/setup.sh"],
                "git_hooks": ["pre-push"],
                "precommit_config": True,
                "licence_file": True,
            },
            "laptop": {
                "personal_skills": ["code-only", "grilling"],
                "plugins": [{"id": "off@mk", "enabled": False}, {"id": "tdd@mk", "enabled": True}],
                "user_hook_events": ["PreToolUse", "Stop"],
                "user_instruction_files": [os.path.join(home, "CLAUDE.md"), os.path.join(home, "RULES.md"),
                                           os.path.join(home, "sub", "MORE.md")],
            },
            "usage": {
                "transcript_dirs": 1, "transcripts": 1, "unreadable": 0,
                "oldest": "2026-10-01", "newest": "2026-11-03",
                "skills": {"grilling": 1, "tdd:red-green": 1},
                "hook_events": {},
                "skills_named_in_instructions": ["grilling", "local-skill", "tdd:red-green"],
            },
        }
        self.assertEqual(fx.survey(), expected)

    def test_survey_of_bare_folder(self):
        fx = Fixture(self)
        repo = fx.survey()["repo"]
        self.assertIsNone(repo["remote"])
        self.assertEqual((repo["git_hooks"], repo["licence_file"], repo["precommit_config"]), ([], False, False))


if __name__ == "__main__":
    unittest.main()
