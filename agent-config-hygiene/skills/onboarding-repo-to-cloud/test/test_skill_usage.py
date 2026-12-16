"""Synthetic fixtures for skill_usage.py: no real transcript is ever read here."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "skill_usage.py")
CANARY = "CANARY-9f3 secret text"


def call(name, call_id, day="2026-11-02"):
    return {"type": "assistant", "timestamp": day + "T10:00:00Z", "message": {"content": [
        {"type": "text", "text": CANARY},
        {"type": "tool_use", "id": call_id, "name": "Skill", "input": {"skill": name, "args": CANARY}}]}}


def typed(name, day="2026-11-03"):
    return {"type": "user", "timestamp": day + "T10:00:00Z", "message": {"content": CANARY},
            "invokedSkill": {"name": name, "path": CANARY}}


class SkillUsage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.join(tmp.name, "home")
        self.repo = os.path.join(tmp.name, "work", "my.repo")
        os.makedirs(self.home)
        os.makedirs(self.repo)
        self.key = re.sub(r"[^A-Za-z0-9]", "-", self.repo)

    def transcript(self, folder, name, *records):
        path = os.path.join(self.home, "projects", folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            for record in records:
                handle.write((record if isinstance(record, str) else json.dumps(record)) + "\n")
        return path

    def run_script(self):
        done = subprocess.run([sys.executable, SCRIPT, "--repo", self.repo, "--claude-home", self.home],
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr[-300:])
        self.assertNotIn("CANARY", done.stdout + done.stderr)
        return json.loads(done.stdout)

    def test_counts_here_and_everywhere(self):
        self.transcript(self.key, "a.jsonl", call("grilling", "t1"), call("grilling", "t1"),  # one call, two lines
                        {"type": "assistant", "attributionSkill": "grilling", "message": {"content": []}},
                        {"type": "api-request-blob", "message": call("grilling", "t9")["message"]})
        self.transcript(self.key + "--claude-worktrees-x", "b.jsonl", typed("grilling"))
        self.transcript(self.key + "-other", "c.jsonl", typed("grilling", day="2026-12-01"), typed("x:y"))
        result = self.run_script()
        self.assertEqual(result["skills"], {
            "grilling": {"here": 2, "everywhere": 3, "projects": 2, "last": "2026-12-01"},
            "x:y": {"here": 0, "everywhere": 1, "projects": 1, "last": "2026-11-03"}})
        self.assertEqual(list(result["skills"]), ["grilling", "x:y"])
        self.assertEqual((result["transcripts_here"], result["transcripts"]), (2, 3))
        self.assertEqual((result["oldest"], result["newest"]), ("2026-11-02", "2026-12-01"))

    def test_run_from_a_worktree_counts_the_project(self):
        self.transcript(self.key, "a.jsonl", typed("grilling"))
        self.repo = os.path.join(self.repo, ".claude", "worktrees", "x")
        self.assertEqual(self.run_script()["skills"]["grilling"]["here"], 1)

    def test_prints_no_transcript_text(self):
        self.transcript(self.key, "a.jsonl", call(CANARY, "t1"), typed(CANARY), CANARY,
                        typed("lowercase " + CANARY), typed("trailing-newline\n"), typed("fine"),
                        {"type": "user", "timestamp": CANARY, "message": {"content": CANARY}})
        self.transcript(self.key, "a/subagents/s.jsonl", typed("nested"))
        result = self.run_script()
        self.assertEqual(list(result["skills"]), ["fine"])
        self.assertEqual(result["unreadable"], 1)

    def test_survives_broken_lines(self):
        self.transcript(self.key, "a.jsonl", "[" * 200_000, '{"type": "us', "", "[1]", typed("after"))
        result = self.run_script()
        self.assertEqual((result["unreadable"], list(result["skills"])), (2, ["after"]))

    def test_unreadable_file_is_counted(self):
        path = self.transcript(self.key, "a.jsonl", typed("hidden"))
        os.chmod(path, 0)
        if os.access(path, os.R_OK):
            self.skipTest("running as a user who can read anything")
        result = self.run_script()
        self.assertEqual((result["unreadable"], result["transcripts"], result["skills"]), (1, 0, {}))

    def test_no_history_at_all(self):
        self.assertEqual(self.run_script(), {"transcripts_here": 0, "transcripts": 0, "unreadable": 0,
                                             "oldest": None, "newest": None, "skills": {}})


if __name__ == "__main__":
    unittest.main()
