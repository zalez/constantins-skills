"""Fixtures are invented; the fake gh serves them, so no real GitHub call is ever made."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "triage.py")
FAKE_GH = os.path.join(HERE, "fake_gh.py")
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import triage  # noqa: E402

TODAY = "2026-12-17"
SET_LABELS = ("importance: high", "urgency: low", "size: M")  # what a triage comment sets
RATING = {"importance": "high", "importance_why": "core", "urgency": "low", "urgency_why": "no date",
          "size": "M", "who": "agent", "waiting_for": None, "due": None, "weekly_cost": None,
          "recheck": None, "verdict": None, "verdict_why": None, "reopen_when": None}


def issue(number, title="Title", body="Body", labels=SET_LABELS, milestone=None):
    return {"number": number, "title": title, "body": body, "state": "open",
            "labels": [{"name": n} for n in labels], "updated_at": "2026-12-01T10:00:00Z",
            "html_url": "https://example.test/o/n/issues/%d" % number,
            "milestone": milestone}


def triage_comment(comment_id, issue_, assoc="OWNER", seen=0, **extra):
    data = dict(RATING, quadrant="plan", labels=list(SET_LABELS), seen=seen,
                content=triage.content_hash(issue_["title"], issue_["body"]))
    data.update(extra)
    return {"id": comment_id, "user": {"login": "maintainer"}, "author_association": assoc,
            "body": "Triage\n\n" + triage.write_marker(data)}


def human_comment(comment_id, assoc="OWNER"):
    return {"id": comment_id, "user": {"login": "someone"}, "author_association": assoc, "body": "hello"}


class Fetch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        wrapper = os.path.join(self.bin, "gh")
        with open(wrapper, "w") as handle:
            handle.write('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, FAKE_GH))
        os.chmod(wrapper, 0o755)
        self.state = os.path.join(self.tmp, "state.json")
        self.log = os.path.join(self.tmp, "log.jsonl")
        self.out = os.path.join(self.tmp, "out")

    def write_state(self, issues, comments=None, push=True, milestones=(), labels=()):
        with open(self.state, "w") as handle:
            json.dump({"repo": "o/n", "private": False, "push": push, "issues": issues,
                       "comments": {str(k): v for k, v in (comments or {}).items()},
                       "milestones": list(milestones),
                       "labels": [{"name": n, "color": "ffffff", "description": ""} for n in labels]}, handle)

    def run_cmd(self, repo="o/n", today=TODAY):
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"],
                   FAKE_GH_STATE=self.state, FAKE_GH_LOG=self.log)
        return subprocess.run([sys.executable, SCRIPT, "fetch", "--repo", repo, "--dir", self.out,
                               "--today", today], capture_output=True, env=env, check=False)

    def run_fetch(self, issues, comments=None, **kwargs):
        self.write_state(issues, comments, **kwargs)
        done = self.run_cmd()
        stdout = done.stdout.decode("utf-8")
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8")[-400:])
        self.lines = [line for line in stdout.splitlines() if line.startswith("#")]
        self.stdout = stdout
        return stdout

    def states(self):
        return {int(line.split("\t")[0][1:]): line.split("\t")[1] for line in self.lines}

    def stored(self, name):
        with open(os.path.join(self.out, name), encoding="utf-8") as handle:
            return json.load(handle)

    def test_marker_round_trip(self):
        text = triage.write_marker({"why": "a --> b"})
        self.assertEqual(triage.read_marker(text), {"why": "a --> b"})
        self.assertEqual(text.count("-->"), 1)
        self.assertIsNone(triage.read_marker("no marker"))
        self.assertIsNone(triage.read_marker(None))

    def test_quadrant(self):
        self.assertEqual([triage.quadrant(i, u) for i, u in
                          [("high", "high"), ("medium", "high"), ("high", "low"), ("medium", "medium"),
                           ("low", "high"), ("low", "medium"), ("low", "low")]],
                         ["now", "now", "plan", "plan", "quick", "neither", "neither"])
        with self.assertRaises(ValueError):
            triage.quadrant("urgent", "low")

    def test_stranger_marker_ignored(self):
        one = issue(1)
        two = issue(2)
        self.run_fetch([one, two], {1: [triage_comment(10, one, assoc="NONE")],
                                    2: [triage_comment(20, two, assoc="OWNER")]})
        self.assertEqual(self.states(), {1: "new", 2: "unchanged"})

    def test_states(self):
        new = issue(1)
        title = issue(2, title="Old title")
        newer = issue(3)
        gone = issue(4, labels=["urgency: low", "size: M"])  # "importance: high" was removed by hand
        due = issue(5)
        later = issue(6)
        same = issue(7)
        both = issue(8, title="Old", labels=["urgency: low", "size: M"])  # changed AND corrected
        title_comment = triage_comment(20, title, seen=0)
        title["title"] = "New title"
        both_comment = triage_comment(80, both, seen=0)
        both["title"] = "Newer"
        self.run_fetch(
            [new, title, newer, gone, due, later, same, both],
            {2: [title_comment], 3: [triage_comment(30, newer, seen=5), human_comment(31)],
             4: [triage_comment(40, gone, seen=0)],
             5: [triage_comment(50, due, seen=0, recheck=TODAY)],
             6: [triage_comment(60, later, seen=0, recheck="2026-12-18")],
             7: [human_comment(3), triage_comment(70, same, seen=5)],  # the human comment is older
             8: [both_comment]})
        self.assertEqual(self.states(), {1: "new", 2: "changed", 3: "changed", 4: "corrected",
                                         5: "recheck", 6: "unchanged", 7: "unchanged", 8: "changed"})

    def test_second_page_is_read(self):
        self.run_fetch([issue(n) for n in range(1, 102)])
        self.assertEqual(len(self.lines), 101)
        with open(self.log) as handle:
            paths = [json.loads(line)["path"] for line in handle]
        self.assertTrue(any("issues" in p and "page=2" in p for p in paths), paths)

    def test_second_page_of_comments_is_read(self):
        one = issue(1)
        comments = [human_comment(n) for n in range(1, 101)] + [triage_comment(101, one, seen=100)]
        self.run_fetch([one], {1: comments})
        self.assertEqual(self.states(), {1: "unchanged"})

    def test_empty_body(self):
        none, empty = issue(1, body=None), issue(2, body="")
        self.run_fetch([none, empty], {1: [triage_comment(10, none)], 2: [triage_comment(20, empty)]})
        self.assertEqual(self.states(), {1: "unchanged", 2: "unchanged"})
        self.assertEqual(triage.content_hash("t", None), triage.content_hash("t", ""))

    def test_pull_requests_left_out_and_only_reads(self):
        pr = dict(issue(2), pull_request={"url": "x"})
        self.run_fetch([issue(1), pr])
        self.assertEqual(self.states(), {1: "new"})
        with open(self.log) as handle:
            self.assertEqual({json.loads(line)["method"] for line in handle}, {"GET"})

    def test_top_matter_and_files(self):
        mile = {"number": 1, "title": "M1 · First", "description": "d", "due_on": "2026-12-31T00:00:00Z",
                "state": "open"}
        old = {"number": 2, "title": "Old", "description": None, "due_on": None, "state": "closed"}
        used = {"number": 3, "title": "Used", "description": None, "due_on": None, "state": "closed"}
        one = issue(1, labels=["bug"], milestone={"number": 1, "title": "M1 · First"})
        two = issue(2, milestone={"number": 3, "title": "Used"})
        three = issue(3, milestone={"number": 1, "title": "M1 · First"})
        out = self.run_fetch([one, two, three], {3: [triage_comment(30, three)]}, push=False,
                             milestones=[mile, old, used], labels=["bug", "importance: high"])
        for expected in ("bug", "importance: high", "M1 · First", "Old", "Used", "push access: no"):
            self.assertIn(expected, out)
        self.assertIn("#1\tnew\tbug\tM1 · First\tTitle", out)
        data = self.stored("issues.json")
        self.assertEqual((data["repo"], data["date"], data["push"], data["private"]), ("o/n", TODAY, False, False))
        self.assertEqual([m["title"] for m in data["milestones"]], ["M1 · First", "Old", "Used"])
        self.assertEqual([l["name"] for l in data["labels"]], ["bug", "importance: high"])
        item = [i for i in data["issues"] if i["number"] == 3][0]
        self.assertEqual((item["triage_state"], item["marker_comment_id"], item["milestone"]),
                         ("unchanged", 30, "M1 · First"))
        self.assertEqual(item["marker"]["quadrant"], "plan")
        self.assertEqual(item["comments"][0]["association"], "OWNER")
        self.assertEqual(sorted(item), sorted(["number", "title", "body", "labels", "milestone", "updated_at",
                                               "html_url", "state", "triage_state", "comments", "marker",
                                               "marker_comment_id"]))
        ratings = self.stored("ratings.json")
        self.assertEqual(ratings["repo"], "o/n")
        self.assertEqual([m["title"] for m in ratings["milestones"]], ["M1 · First", "Used"])  # closed, in use
        self.assertEqual(ratings["milestones"][0]["due"], "2026-12-31")
        self.assertEqual(sorted(ratings["ratings"]), ["3"])  # only non-new issues carry a rating
        carried = ratings["ratings"]["3"]
        self.assertEqual(carried["importance"], "high")
        self.assertEqual(carried["milestone"], "M1 · First")  # from GitHub
        for meta in ("quadrant", "labels", "content", "seen"):
            self.assertNotIn(meta, carried)

    def test_milestone_comes_from_github_not_comment(self):
        one = issue(1, milestone={"number": 1, "title": "Now"})
        comment = triage_comment(10, one, milestone="Stale")
        self.run_fetch([one], {1: [comment]}, milestones=[{"number": 1, "title": "Now", "state": "open"}])
        self.assertEqual(self.stored("ratings.json")["ratings"]["1"]["milestone"], "Now")

    def test_closed_issues_are_not_listed(self):
        closed = dict(issue(2), state="closed")
        self.run_fetch([issue(1), closed])
        self.assertEqual(self.states(), {1: "new"})

    def test_exactly_100_issues(self):
        self.run_fetch([issue(n) for n in range(1, 101)])
        self.assertEqual(len(self.lines), 100)

    def test_failing_gh_exits_non_zero(self):
        self.write_state([issue(1)])
        done = self.run_cmd(repo="other/repo")
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.out, "issues.json")))

    def test_impossible_date_refused(self):
        self.write_state([issue(1)])
        self.assertNotEqual(self.run_cmd(today="2026-13-45").returncode, 0)

    def test_stranger_fake_next_to_real_marker(self):
        one = issue(1)
        self.run_fetch([one], {1: [triage_comment(10, one, importance="medium"),
                                   triage_comment(11, one, assoc="NONE", importance="low")]})
        self.assertEqual(self.states(), {1: "changed"})  # the stranger's comment is a newer comment
        self.assertEqual(self.stored("issues.json")["issues"][0]["marker_comment_id"], 10)

    def test_newest_of_two_trusted_markers_wins(self):
        one = issue(1)
        self.run_fetch([one], {1: [triage_comment(10, one, seen=0, importance="low"),
                                   triage_comment(20, one, seen=10, importance="high")]})
        self.assertEqual(self.states(), {1: "unchanged"})
        self.assertEqual(self.stored("ratings.json")["ratings"]["1"]["importance"], "high")

    def test_contributor_is_not_trusted(self):
        one = issue(1)
        self.run_fetch([one], {1: [triage_comment(10, one, assoc="CONTRIBUTOR")]})
        self.assertEqual(self.states(), {1: "new"})

    def test_wrong_shape_marker_means_changed(self):
        broken = [{"labels": "importance: high"}, {"labels": [1]}, {"content": 5}, {"seen": True},
                  {"seen": "9"}, {"recheck": 20261217}, {"recheck": "soon"}, {"importance": "urgent"},
                  {"urgency": None}, {"why": None, "size": 3}, {"waiting_for": ["x"]}]
        issues = [issue(n) for n in range(1, len(broken) + 1)]
        comments = {i["number"]: [triage_comment(100 + i["number"], i, **extra)]
                    for i, extra in zip(issues, broken)}
        self.run_fetch(issues, comments)
        self.assertEqual(set(self.states().values()), {"changed"})
        self.assertEqual(self.stored("ratings.json")["ratings"], {})

    def test_deeply_nested_marker_is_ignored(self):
        deep = "[" * 100000 + "]" * 100000
        self.assertIsNone(triage.read_marker("<!-- eisenhower-triage:v1 %s -->" % deep))
        triage.read_marker('<!-- eisenhower-triage:v1 {"a": %s} -->' % deep)  # must not raise

    def test_refetch_keeps_ratings_and_milestones(self):
        one, two, three = issue(1), issue(2), issue(3)
        self.run_fetch([one, two], {1: [triage_comment(10, one)]})
        saved = self.stored("ratings.json")
        saved["ratings"]["1"]["importance_why"] = "edited by hand"
        saved["ratings"]["9"] = dict(saved["ratings"]["1"])  # an issue that is no longer open
        saved["milestones"].append({"number": None, "title": "New", "description": "", "due": None,
                                    "close": False})
        saved["scheme"]["replaces"] = ["P1"]
        with open(os.path.join(self.out, "ratings.json"), "w") as handle:
            json.dump(saved, handle)
        out = self.run_fetch([one, two, three], {1: [triage_comment(10, one)], 3: [triage_comment(30, three)]})
        kept = self.stored("ratings.json")
        self.assertEqual(sorted(kept["ratings"]), ["1", "3"])  # 9 dropped, 3 drafted, 2 is new
        self.assertEqual(kept["ratings"]["1"]["importance_why"], "edited by hand")
        self.assertEqual(kept["milestones"][-1]["title"], "New")
        self.assertEqual(kept["scheme"]["replaces"], ["P1"])
        self.assertEqual(len([l for l in out.splitlines() if "ratings.json" in l]), 1)

    def test_refetch_for_another_repo_is_an_error(self):
        self.run_fetch([issue(1)])
        other = self.stored("ratings.json")
        other["repo"] = "x/y"
        with open(os.path.join(self.out, "ratings.json"), "w") as handle:
            json.dump(other, handle)
        done = self.run_cmd()
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.stored("ratings.json")["repo"], "x/y")

    def test_milestones_include_closed_ones(self):
        gone = {"number": 2, "title": "Done", "state": "closed"}
        self.run_fetch([issue(1)], milestones=[gone])
        self.assertEqual([m["title"] for m in self.stored("issues.json")["milestones"]], ["Done"])


if __name__ == "__main__":
    unittest.main()
