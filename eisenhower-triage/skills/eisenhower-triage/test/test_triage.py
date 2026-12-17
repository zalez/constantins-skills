"""Fixtures are invented; the fake gh serves them, so no real GitHub call is ever made."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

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
            "created_at": "2026-11-02T09:00:00Z",
            "html_url": "https://example.test/o/n/issues/%d" % number,
            "milestone": milestone}


def triage_comment(comment_id, issue_, assoc="OWNER", seen=0, **extra):
    data = dict(RATING, quadrant="plan", labels=list(SET_LABELS), seen=seen,
                content=triage.content_hash(issue_["title"], issue_["body"]))
    data.update(extra)
    return {"id": comment_id, "user": {"login": "maintainer"}, "author_association": assoc,
            "body": "**Triage 2026-12-01: Planned**\n\n" + triage.write_marker(data)}


def human_comment(comment_id, assoc="OWNER"):
    return {"id": comment_id, "user": {"login": "someone"}, "author_association": assoc, "body": "hello"}


class FakeGitHub:
    """A temp folder, the fake gh on PATH, and helpers to run fetch against a fixture."""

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

    def write_state(self, issues, comments=None, push=True, milestones=(), labels=(), **extra):
        with open(self.state, "w") as handle:
            json.dump(dict({"repo": "o/n", "private": False, "push": push, "issues": issues,
                            "comments": {str(k): v for k, v in (comments or {}).items()},
                            "milestones": list(milestones),
                            "labels": [{"name": n, "color": "ffffff", "description": ""} for n in labels]},
                           **extra), handle)

    def env(self):
        return dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"],
                    FAKE_GH_STATE=self.state, FAKE_GH_LOG=self.log)

    def run_cmd(self, repo="o/n", today=TODAY):
        return subprocess.run([sys.executable, SCRIPT, "fetch", "--repo", repo, "--dir", self.out,
                               "--today", today], capture_output=True, env=self.env(), check=False)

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


class Fetch(FakeGitHub, unittest.TestCase):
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
        done = dict(issue(4, milestone={"number": 1, "title": "M1 · First"}), state="closed")
        out = self.run_fetch([one, two, three, done], {3: [triage_comment(30, three)]}, push=False,
                             milestones=[mile, old, used], labels=["bug", "importance: high"])
        self.assertIn("milestone 1: M1 · First (open, due 2026-12-31, 2 open and 1 closed issues)", out)
        self.assertIn("milestone 2: Old (closed, due none, 0 open and 0 closed issues)", out)
        stored = self.stored("issues.json")["milestones"][0]
        self.assertEqual((stored["open_issues"], stored["closed_issues"]), (2, 1))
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
                                               "comment_count", "created_at",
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

    def test_label_case_is_no_correction(self):
        one = issue(1, labels=["Importance: High", "URGENCY: LOW", "size: m"])
        self.run_fetch([one], {1: [triage_comment(10, one)]})
        self.assertEqual(self.states(), {1: "unchanged"})

    def test_copied_marker_is_not_a_triage_comment(self):
        one = issue(1)
        copied = dict(triage_comment(10, one), body="As noted before:\n" + triage_comment(10, one)["body"])
        self.run_fetch([one], {1: [copied]})
        self.assertEqual(self.states(), {1: "new"})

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

    def test_second_scale_label_by_hand_is_a_correction_once_the_scheme_is_known(self):
        one = issue(1, labels=list(SET_LABELS) + ["importance: low"])
        self.run_fetch([one], {1: [triage_comment(10, one)]})
        self.assertEqual(self.states(), {1: "unchanged"})  # no scheme yet: validate catches it
        self.run_fetch([one], {1: [triage_comment(10, one)]})  # ratings.json kept: its scheme tells
        self.assertEqual(self.states(), {1: "corrected"})

    def test_reopened_issue_loses_its_verdict(self):
        closing = dict(verdict="close", verdict_why="nobody asked", reopen_when="a user asks")
        done = dict(verdict="done", verdict_why="shipped", reopen_when=None)
        one, two, three = issue(1), issue(2), issue(3, title="Old")
        comment = triage_comment(30, three, **closing)
        three["title"] = "New"  # changed and reopened: changed wins, the verdict goes all the same
        self.run_fetch([one, two, three], {1: [triage_comment(10, one, **closing)],
                                           2: [triage_comment(20, two, **done)], 3: [comment]})
        self.assertEqual(self.states(), {1: "reopened", 2: "reopened", 3: "changed"})
        drafted = self.stored("ratings.json")["ratings"]
        for number in ("1", "2", "3"):
            self.assertEqual([drafted[number][k] for k in ("verdict", "verdict_why", "reopen_when")], [None] * 3)
        with open(os.path.join(self.out, "issues.md"), encoding="utf-8") as handle:
            self.assertIn("## #1 ", handle.read())

    def test_issues_md_holds_what_needs_reading(self):
        new = issue(1, title="Needs reading", body="The body text")
        same = issue(2, title="Already rated", body="Hidden body")
        comment = dict(human_comment(5, assoc="NONE"), body="A drive-by report")
        self.run_fetch([new, same], {1: [comment], 2: [triage_comment(20, same)]})
        with open(os.path.join(self.out, "issues.md"), encoding="utf-8") as handle:
            text = handle.read()
        for expected in ("#1", "Needs reading", "new", "The body text", "A drive-by report", "someone", "NONE",
                         "created 2026-11-02", "updated 2026-12-01"):
            self.assertIn(expected, text)
        self.assertIn("#2 Already rated", text)
        self.assertNotIn("Hidden body", text)

    def test_missing_gh_is_one_clear_line(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        self.write_state([issue(1)])
        done = subprocess.run([sys.executable, SCRIPT, "fetch", "--repo", "o/n", "--dir", self.out],
                              env=dict(self.env(), PATH=empty), capture_output=True, check=False)
        err = done.stderr.decode("utf-8")
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("gh", err)

    def test_milestones_include_closed_ones(self):
        gone = {"number": 2, "title": "Done", "state": "closed"}
        self.run_fetch([issue(1)], milestones=[gone])
        self.assertEqual([m["title"] for m in self.stored("issues.json")["milestones"]], ["Done"])


SCHEME = {"importance": {l: "importance: " + l for l in triage.LEVELS},
          "urgency": {l: "urgency: " + l for l in triage.LEVELS},
          "size": {"S": "size: S", "M": "size: M", "L": "size: L"}, "replaces": []}


def stage(title, number=None, **extra):
    return dict({"number": number, "title": title, "description": "", "due": None, "close": False}, **extra)


class Show(unittest.TestCase):
    """show and validate work on the two files only; no gh is involved."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.issues = {}
        self.rated = {}
        self.scheme = json.loads(json.dumps(SCHEME))
        self.hidden = set()  # milestone numbers GitHub does not know
        self.milestones = [stage("M1 · First", 1), stage("M2 · Second", 2), stage("Code Health", 3)]

    def add(self, number, title="Title", milestone=None, marker=None, **rating):
        self.issues[number] = {"number": number, "title": title, "body": "Body", "state": "open",
                               "milestone": milestone, "labels": [], "comments": [], "comment_count": 0,
                               "marker": marker, "marker_comment_id": None}
        self.rated[str(number)] = dict(RATING, milestone=milestone, **rating)

    def files(self):
        issues = {"repo": "o/n", "date": TODAY, "push": True, "labels": [], "milestones": [
            {"number": m["number"], "title": m["title"], "state": "open"} for m in self.milestones
            if m["number"] and m["number"] not in self.hidden], "issues": [self.issues[n] for n in sorted(self.issues)]}
        ratings = {"repo": "o/n", "scheme": self.scheme, "milestones": self.milestones, "ratings": self.rated}
        return issues, ratings

    def errors(self):
        return triage.validate(*self.files())

    def show(self, view=None):
        issues, ratings = self.files()
        for name, data in (("issues.json", issues), ("ratings.json", ratings)):
            with open(os.path.join(self.dir, name), "w", encoding="utf-8") as handle:
                json.dump(data, handle)
        cmd = [sys.executable, SCRIPT, "show", "--dir", self.dir] + (["--view", view] if view else [])
        done = subprocess.run(cmd, capture_output=True, check=False)
        self.code = done.returncode
        self.stderr = done.stderr.decode("utf-8")
        return done.stdout.decode("utf-8")

    @staticmethod
    def section(out, heading):
        lines, inside = [], False
        for line in out.splitlines():
            if line.startswith("## "):
                inside = line[3:].strip() == heading
            elif inside and line.strip():
                lines.append(line)
        return lines

    @staticmethod
    def numbers(lines):
        return [int(n) for line in lines for n in re.findall(r"#(\d+)", line)]

    def test_missing_recheck_means_none(self):
        item = {"title": "t", "body": "b", "labels": list(SET_LABELS)}
        marker = dict(RATING, quadrant="plan", labels=list(SET_LABELS), seen=0,
                      content=triage.content_hash("t", "b"))
        del marker["recheck"]
        self.assertEqual(triage.triage_state(item, [], marker, 1, TODAY), "unchanged")

    def test_valid_data_has_no_errors(self):
        del self.scheme["importance"]["low"]  # a scheme may lack a level nobody uses
        self.add(1, milestone="M1 · First")
        self.add(2, importance="medium", urgency="high", due="2026-12-20", who="waiting", waiting_for="legal",
                 verdict="keep", verdict_why="`@name` stays", importance_why="see `@x`")
        self.add(3, importance="high", urgency="high", weekly_cost="two hours")
        self.assertEqual(self.errors(), [])
        issues, ratings = self.files()  # renamed in ratings.json; a rating may still use GitHub's title
        ratings["milestones"][0]["title"] = "M1 · Renamed"
        self.assertEqual(triage.validate(issues, ratings), [])

    def test_validate(self):
        def broken(name, change, keyword, number="#1"):
            with self.subTest(name):
                self.setUp()
                self.add(1, milestone="M1 · First")
                self.add(2)
                change(self)
                found = [e for e in self.errors() if keyword in e and number in e]
                self.assertTrue(found, (keyword, self.errors()))

        broken("no rating", lambda s: s.rated.pop("1"), "without a rating")
        broken("no issue", lambda s: s.rated.update({"99": dict(RATING)}), "no open issue", "99")
        broken("level missing in scheme", lambda s: s.scheme["importance"].pop("high"), "scheme")
        broken("unknown level", lambda s: s.rated["1"].update(importance="urgent"), "importance")
        broken("size missing", lambda s: s.rated["1"].update(size="XL"), "size")
        broken("urgent without proof", lambda s: s.rated["1"].update(urgency="high"), "urgent")
        broken("neither without verdict", lambda s: s.rated["1"].update(importance="low"), "verdict")
        broken("verdict without why", lambda s: s.rated["1"].update(verdict="keep"), "verdict_why")
        broken("close without reopen", lambda s: s.rated["1"].update(
            verdict="close", verdict_why="x"), "reopen_when")
        broken("bad verdict", lambda s: s.rated["1"].update(verdict="drop", verdict_why="x"), "verdict")
        broken("waiting without name", lambda s: s.rated["1"].update(who="waiting"), "waiting_for")
        broken("bad who", lambda s: s.rated["1"].update(who="robot"), "who")
        broken("unknown milestone", lambda s: s.rated["1"].update(milestone="Nope"), "milestone")
        broken("mention", lambda s: s.rated["1"].update(importance_why="ask @someone"), "@")
        broken("mention in milestone", lambda s: s.milestones[0].update(description="cc @x"), "@", "M1")
        broken("mention after code span", lambda s: s.rated["1"].update(
            verdict_why="`@a` and @b", verdict="keep"), "@")
        broken("mention across fields", lambda s: s.rated["1"].update(
            importance_why="a `b", urgency_why="c` @bob"), "@bob")
        broken("mention between two fields' backticks", lambda s: s.rated["1"].update(
            importance_why="a `b @bob", urgency_why="c` d"), "@bob")
        broken("mention in weekly cost", lambda s: s.rated["1"].update(
            urgency="high", weekly_cost="ask @bob"), "@bob")
        broken("mention in a label", lambda s: s.scheme["size"].update(M="@team"), "@team")
        broken("comment too long", lambda s: s.rated["1"].update(importance_why="x" * 70000), "65536")
        broken("bad due", lambda s: s.rated["1"].update(due="2026-02-31"), "due")
        broken("bad recheck", lambda s: s.rated["1"].update(recheck="soon"), "recheck")
        broken("text of wrong type", lambda s: s.rated["1"].update(importance_why=5), "importance_why")
        broken("rating of wrong type", lambda s: s.rated.update({"1": "high"}), "rating")
        broken("size of wrong type", lambda s: s.rated["1"].update(size=["S"]), "size")
        broken("closed milestone", lambda s: s.milestones[0].update(close=True), "milestone")
        broken("milestone of wrong type", lambda s: s.rated["1"].update(milestone=3), "milestone")
        with self.subTest("whole file of wrong shape"):
            self.setUp()
            self.assertTrue(triage.validate({"issues": self.issues}, {"ratings": []}))
            self.assertTrue(triage.validate({"issues": []}, {"ratings": {}, "scheme": [], "milestones": 5}))

    def test_show_prints_only_errors_and_exits_1(self):
        self.add(1)
        self.rated.pop("1")
        out = self.show()
        self.assertEqual(self.code, 1)
        self.assertIn("#1", out)
        self.assertNotIn("## Now", out)
        self.assertEqual(self.show("map").count("## "), 0)

    def test_next_is_three_and_skips_waiting(self):
        self.add(1, who="waiting", waiting_for="the vendor")
        for number in (2, 3, 4, 5, 6):
            self.add(number)
        self.add(7, importance="high", urgency="high", due="2026-12-20", who="waiting", waiting_for="a reply")
        out = self.show()
        self.assertEqual(self.code, 0, out)
        self.assertEqual(self.numbers(self.section(out, "Next")), [2, 3, 4])
        self.assertEqual(self.numbers(self.section(out, "Planned")), [1, 5, 6])
        now = self.section(out, "Now")
        self.assertEqual(self.numbers(now), [7])
        self.assertIn("the vendor", "\n".join(self.section(out, "Planned")))
        self.assertIn("a reply", now[0])
        self.assertIn("2026-12-20", now[0])
        self.assertIn("core", now[0])

    def test_now_shows_cost_and_order(self):
        self.add(1, importance="medium", urgency="high", weekly_cost="3 hours")
        self.add(2, importance="high", urgency="high", due="2026-12-18")
        out = self.show()
        now = self.section(out, "Now")
        self.assertEqual(self.numbers(now), [2, 1])
        self.assertIn("3 hours", now[1])

    def test_earlier_stage_wins_tie(self):
        self.add(1)
        self.add(2, milestone="Code Health")
        self.add(3, milestone="M2 · Second")
        self.add(4, milestone="M1 · First")
        out = self.show()
        self.assertEqual(self.numbers(self.section(out, "Next") + self.section(out, "Planned")), [4, 3, 2, 1])

    def test_size_then_number_break_ties(self):
        self.add(1, size="L")
        self.add(2, size="S")
        self.add(3, size="S")
        out = self.show()
        self.assertEqual(self.numbers(self.section(out, "Next")), [2, 3, 1])

    def test_quadrants_and_verdict_lines(self):
        self.add(1, importance="low", urgency="high", due="2026-12-20")
        self.add(2, importance="low", urgency="low", verdict="close", verdict_why="no demand",
                 reopen_when="someone asks")
        self.add(3, importance="low", urgency="low", verdict="keep", verdict_why="needed for the demo")
        out = self.show()
        self.assertEqual(self.numbers(self.section(out, "Quick")), [1])
        neither = self.section(out, "Neither")
        self.assertEqual(self.numbers(neither), [2, 3])
        self.assertTrue("no demand" in neither[0] and "someone asks" in neither[0], neither)
        self.assertIn("needed for the demo", neither[1])
        for heading in ("Now", "Next", "Planned"):
            self.assertIn("## " + heading, out)

    def test_map_has_every_issue_once(self):
        self.add(1, milestone="M1 · First")
        self.add(2, milestone="M2 · Second", importance="low", urgency="high", due="2026-12-20")
        self.add(3, milestone="Code Health")
        self.add(4)
        self.add(5, milestone="M1 · First", importance="low", urgency="low", verdict="keep", verdict_why="x")
        self.milestones.append(stage("Done", 4, close=True))
        out = self.show("map")
        self.assertEqual(self.code, 0, out)
        table = [l for l in out.splitlines() if l.startswith("|")]
        for number in range(1, 6):
            self.assertEqual(sum(l.count("#%d " % number) for l in table), 1, number)
        cells = [[c.strip() for c in re.split(r"(?<!\\)\|", l)[1:-1]] for l in table]
        self.assertEqual(cells[0][1:], ["M1 · First", "M2 · Second", "Theme: Code Health", "No milestone"])
        rows = {c[0]: c[1:] for c in cells[2:]}
        self.assertEqual(list(rows), ["Now", "Planned", "Quick", "Neither"])
        self.assertIn("#1 ", rows["Planned"][0])
        self.assertIn("#2 ", rows["Quick"][1])
        self.assertIn("#3 ", rows["Planned"][2])
        self.assertIn("#4 ", rows["Planned"][3])
        self.assertIn("#5 ", rows["Neither"][0])
        self.assertEqual(rows["Now"], [""] * 4)  # nothing urgent stays visible as an empty row
        self.assertEqual({len(c) for c in cells}, {5})
        self.assertNotIn("Done", out)

    def test_moved(self):
        def marker(quadrant):
            return dict(RATING, quadrant=quadrant, labels=[], content="x", seen=0)
        self.add(1, marker=marker("now"))
        self.add(2, marker=marker("plan"))
        self.add(3, marker={"quadrant": "now"})  # not well formed: skipped
        self.add(4)
        for view in ("matrix", "map"):
            moved = self.section(self.show(view), "Moved")
            self.assertEqual(self.numbers(moved), [1], view)
            self.assertTrue("now" in moved[0] and "plan" in moved[0], moved)
        self.issues[1]["marker"] = marker("plan")
        self.assertNotIn("## Moved", self.show())

    def test_pipe_in_title(self):
        self.add(1, title="a | b\nc")
        out = self.show("map")
        row = [l for l in out.splitlines() if l.startswith("| Planned")][0]
        self.assertEqual(len(re.split(r"(?<!\\)\|", row)), 7)
        self.assertIn("a \\| b c", row)
        self.assertIn("a | b c", self.show("matrix"))

    def expect(self, name, change, keyword, number=""):
        with self.subTest(name):
            self.setUp()
            self.add(1, milestone="M1 · First")
            change(self)
            found = [e for e in self.errors() if keyword in e and number in e]
            self.assertTrue(found, (keyword, self.errors()))

    def test_optional_keys_may_be_missing(self):
        self.add(1, milestone="M1 · First")
        self.add(2, importance="low", urgency="low")
        for key in ("waiting_for", "due", "weekly_cost", "recheck", "verdict", "verdict_why", "reopen_when",
                    "milestone"):
            del self.rated["1"][key]
        del self.rated["2"]["verdict"]
        self.assertEqual([e for e in self.errors() if "#1" in e], [])
        self.rated["2"].update(importance="high")
        out = self.show()
        self.assertEqual(self.code, 0, out)
        self.assertEqual(self.show("map").count("#1 "), 1)

    def test_both_reasons_are_required(self):
        for key in ("importance_why", "urgency_why"):
            for value in ("missing", None, "", "  "):
                self.setUp()
                self.add(1)
                if value == "missing":
                    del self.rated["1"][key]
                else:
                    self.rated["1"][key] = value
                self.assertTrue([e for e in self.errors() if key in e], (key, value))

    def test_moved_ignores_a_stored_quadrant_that_is_not_a_name(self):
        for bad in (5, ["now"], {"a": 1}, "later"):
            self.setUp()
            self.add(1, marker=dict(RATING, quadrant=bad, labels=[], content="x", seen=0))
            out = self.show()
            self.assertEqual(self.code, 0, (bad, self.stderr))
            self.assertNotIn("## Moved", out)
        self.assertFalse(triage.well_formed(dict(RATING, quadrant=5, labels=[], content="x", seen=0)))

    def test_mentions(self):
        for text in ("`x`@bob", "a`x`@bob", "see .@bob", "/@bob", "@bob", "(@bob)", "a `b` c @d",
                     "`@bob``", "``@bob`", "``@bob```", "```@bob``", "`a`` @bob", "@b0b",
                     "確認は@tanaka", "für@bob", "@@bob", "\\`@bob\\`", "a \\`b @bob\\` c"):
            with self.subTest(text):
                self.assertTrue(triage.mentions(text), text)
        for text in ("user@example.org", "`@a` fine", "``@a``", "```@a```", "`` `@a` ``", "``@a`` and `x`",
                     "`a`` @b ``c`", "@ü", "@-x", "@_x", "no mention", None, "first.last@example.org",
                     "x_1@example.org", "`@b\\`"):
            with self.subTest(text):
                self.assertFalse(triage.mentions(text), text)

    def test_skip_is_shown_as_left_alone(self):
        self.add(1, milestone="M1 · First", skip=True)
        self.add(2)
        self.assertEqual(self.errors(), [])
        matrix = self.show()
        self.assertEqual(self.code, 0, matrix)
        self.assertIn("left alone", [l for l in matrix.splitlines() if "#1 " in l][0])
        self.assertNotIn("left alone", [l for l in matrix.splitlines() if "#2 " in l][0])
        row = [l for l in self.show("map").splitlines() if l.startswith("| Planned")][0]
        self.assertEqual(row.count("left alone"), 1, row)

    def test_skip_keeps_every_other_rule(self):
        e = self.expect
        e("skip not true or false", lambda s: s.rated["1"].update(skip="yes"), "skip", "#1")
        e("skip still needs reasons", lambda s: s.rated["1"].update(skip=True, importance_why=""), "importance_why", "#1")
        e("skipped issue sits in a milestone to close", lambda s: (
            s.rated["1"].update(skip=True, milestone=None), s.milestones[0].update(close=True)), "close", "#1")
        self.setUp()
        self.add(1, milestone="M1 · First")
        self.rated["1"].update(milestone=None)
        self.milestones[0].update(close=True)  # not skipped: #1 moves out, so M1 may close
        self.assertEqual(self.errors(), [])

    def test_overrule_a_hand_set_label(self):
        marker = dict(RATING, quadrant="plan", labels=list(SET_LABELS), content="x", seen=0)
        self.add(1, marker=marker)
        self.issues[1]["labels"] = ["importance: medium", "urgency: low", "size: M"]
        self.assertIn("overrule", " ".join(self.errors()))
        self.rated["1"]["overrule"] = "yes"
        self.assertTrue([e for e in self.errors() if "overrule must be" in e], self.errors())
        self.rated["1"]["overrule"] = True
        self.assertEqual(self.errors(), [])
        plan = triage.build_plan(*self.files())
        self.assertEqual(plan["issues"][0]["remove"], ["importance: medium"])
        self.assertNotIn("overrule", triage.read_marker(plan["issues"][0]["comment"]["body"]))

    def test_done_verdict(self):
        self.add(1, verdict="done", verdict_why="shipped in a1b2c3")  # any quadrant
        self.add(2, importance="low", urgency="low", verdict="done", verdict_why="fixed elsewhere")
        self.assertEqual(self.errors(), [])
        out = self.show()
        self.assertEqual(self.numbers(self.section(out, "Done")), [1, 2])
        self.assertIn("done: shipped in a1b2c3", self.section(out, "Done")[0])
        self.assertEqual(self.numbers(self.section(out, "Next") + self.section(out, "Neither")), [])
        heading = triage.visible_text(dict(RATING, verdict="done", verdict_why="x"), list(SET_LABELS), TODAY)
        self.assertEqual(heading.splitlines()[0], "**Triage %s: Done**" % TODAY)
        self.expect("done without evidence", lambda s: s.rated["1"].update(verdict="done"), "verdict_why", "#1")
        self.expect("done with reopen_when", lambda s: s.rated["1"].update(
            verdict="done", verdict_why="x", reopen_when="later"), "reopen_when", "#1")

    def test_recheck_later_keeps_out_of_next(self):
        self.add(1, recheck="2027-01-10")
        self.add(2, recheck=TODAY)
        self.add(3)
        out = self.show()
        self.assertEqual(self.numbers(self.section(out, "Next")), [2, 3])
        planned = self.section(out, "Planned")
        self.assertEqual(self.numbers(planned), [1])
        self.assertIn("recheck 2027-01-10", planned[0])

    def test_map_cuts_titles_and_shows_closing(self):
        self.add(1, title="A very long title that goes on and on and on forever", milestone="Code Health")
        self.add(2, importance="low", urgency="low", verdict="close", verdict_why="x", reopen_when="y")
        self.add(3, verdict="done", verdict_why="shipped")
        out = self.show("map")
        self.assertIn("| Theme: Code Health |", out)
        row = [l for l in out.splitlines() if l.startswith("| Planned")][0]
        cut = re.search(r"#1 (.*?) \(M\)", row).group(1)
        self.assertTrue(cut.endswith("…") and len(cut) <= 40, cut)
        self.assertIn("#3 Title (M) → done", row)
        self.assertIn("#2 Title (M) → close", out)
        self.rated["3"]["skip"] = True
        self.assertIn("#3 Title (M, left alone) |", self.show("map"))

    def test_label_set_by_hand(self):
        marker = dict(RATING, quadrant="plan", labels=list(SET_LABELS), content="x", seen=0)
        self.add(1, marker=dict(marker))
        self.issues[1]["labels"] = list(SET_LABELS) + ["Importance: Medium"]  # a second label, added by hand
        self.add(2, marker=dict(marker))
        self.issues[2]["labels"] = ["importance: medium", "urgency: low", "size: M"]  # replaced by hand
        self.add(3, marker=dict(marker), importance="medium")
        self.issues[3]["labels"] = list(SET_LABELS) + ["importance: medium"]  # our own write, stopped halfway
        self.add(4)
        self.issues[4]["labels"] = ["importance: low", "urgency: high"]  # no triage comment: nothing to compare
        errors = self.errors()
        self.assertEqual([e.split(":")[0] for e in errors], ["#1", "#2"], errors)
        self.assertTrue(all("set by hand" in e and "importance: medium" in e.lower() and "stopped early" in e
                            for e in errors), errors)
        self.rated["1"]["importance"] = self.rated["2"]["importance"] = "medium"
        self.assertEqual(self.errors(), [])

    def test_validate_scheme_and_milestones(self):
        e = self.expect
        e("duplicate titles", lambda s: s.milestones.append(stage("M1 · First")), "duplicate")
        e("scale not an object", lambda s: s.scheme.update(urgency=["high"]), "scheme")
        e("scale missing", lambda s: s.scheme.pop("size"), "scheme")
        e("empty label", lambda s: s.scheme["size"].update(S=""), "scheme")
        e("label not text", lambda s: s.scheme["size"].update(S=3), "scheme")
        e("unknown level key", lambda s: s.scheme["size"].update(HUGE="size: huge"), "scheme")
        e("label twice", lambda s: s.scheme["size"].update(S="importance: high"), "twice")
        e("replaces not a list", lambda s: s.scheme.update(replaces="P0"), "replaces")
        e("replaces not text", lambda s: s.scheme.update(replaces=[1]), "replaces")
        e("replaces a used label", lambda s: s.scheme.update(replaces=["size: S"]), "replaces")
        e("number not an int", lambda s: s.milestones[0].update(number="1"), "number")
        e("number is a bool", lambda s: s.milestones[0].update(number=True), "number")
        e("number unknown to GitHub", lambda s: (s.milestones.append(stage("X", 99)), s.hidden.add(99)), "number")
        e("duplicate number", lambda s: s.milestones.append(stage("Y", 1)), "number")
        e("close not a bool", lambda s: s.milestones[0].update(close="yes"), "close")
        e("blank title", lambda s: s.milestones.append(stage("  ")), "blank")
        e("label too long", lambda s: s.scheme["size"].update(S="x" * 51), "50")
        e("label twice ignoring case", lambda s: s.scheme["size"].update(S="Importance: HIGH"), "twice")
        e("new milestone closed", lambda s: s.milestones.append(stage("Later", close=True)), "cannot be closed")
        with self.subTest("same milestone by number and by title"):
            self.setUp()
            self.add(1)
            issues, ratings = self.files()
            ratings["milestones"][0]["title"] = "M1 · Renamed"  # GitHub still calls #1 "M1 · First"
            ratings["milestones"].append(stage("M1 · First"))
            self.assertTrue([e for e in triage.validate(issues, ratings) if "number" in e])
        e("description not text", lambda s: s.milestones[0].update(description=5), "description")

    def test_weekly_cost(self):
        for bad in (float("nan"), float("inf"), -1, -0.5):
            self.setUp()
            self.add(1, urgency="high", weekly_cost=bad, due="2026-12-20")
            self.assertTrue([e for e in self.errors() if "weekly_cost" in e], bad)
        for nothing in (0, "", "  ", 0.0):
            self.setUp()
            self.add(1, urgency="high", weekly_cost=nothing)
            self.assertTrue([e for e in self.errors() if "urgent" in e], nothing)
        self.setUp()
        self.add(1, urgency="high", weekly_cost="two\nhours")
        self.assertEqual(self.errors(), [])
        now = self.section(self.show(), "Now")
        self.assertEqual(len(now), 1)
        self.assertIn("two hours", now[0])


class OrderMilestones(unittest.TestCase):
    def titles(self, *items):
        stages, themes = triage.order_milestones([stage(t, **x) for t, x in items])
        return [m["title"] for m in stages], [m["title"] for m in themes]

    def test_all_number_parts_count(self):
        titles = ["M2", "M1.10", "M1.2", "M1", "M1.1 · x"]
        self.assertEqual(self.titles(*[(t, {}) for t in titles])[0],
                         ["M1", "M1.1 · x", "M1.2", "M1.10", "M2"])

    def test_order_milestones(self):
        self.assertEqual(self.titles(("M10", {}), ("M2", {}), ("M1", {})), (["M1", "M2", "M10"], []))
        self.assertEqual(self.titles(("B · y", {}), ("A · x", {})), (["A · x", "B · y"], []))
        self.assertEqual(self.titles(("1 · a", {}), ("2: b", {}), ("3. c", {})), (["1 · a", "2: b", "3. c"], []))
        self.assertEqual(self.titles(("M1 · n", {}), ("Plain", {"due": "2026-05-01"})),
                         (["Plain", "M1 · n"], []))
        self.assertEqual(self.titles(("Late", {"due": "2026-09-01"}), ("Early", {"due": "2026-05-01"})),
                         (["Early", "Late"], []))
        self.assertEqual(self.titles(("Code Health", {}), ("A better search", {}), ("M1", {})),
                         (["M1"], ["Code Health", "A better search"]))
        self.assertEqual(self.titles(("M3", {"close": True}), ("M1", {})), (["M1"], []))


ID = re.compile(r"^Change list id: ([0-9a-f]{8})$", re.MULTILINE)
NEW_YES = "show the new list and ask the user again"
REPO_LABELS = ["bug", "help wanted", "priority: P2", "importance: medium"] + list(SET_LABELS)
MILESTONES = [{"number": 1, "title": "M1 · Old name", "description": "first", "due_on": "2026-12-31T08:00:00Z",
               "state": "open"},
              {"number": 2, "title": "Done", "description": "", "due_on": None, "state": "open"}]


class Apply(FakeGitHub, unittest.TestCase):
    """apply against the fake gh. Fixtures are invented."""

    def scenario(self, **state):
        """Five issues that cover every kind of change, and one that needs none."""
        login = issue(1, title="Login fails", labels=["bug", "help wanted", "priority: P2"],
                      milestone={"number": 1, "title": "M1 · Old name"})
        move = issue(2, title="Move me", labels=[], milestone={"number": 2, "title": "Done"})
        old = issue(3, title="Old idea", labels=["importance: medium"])
        edit = issue(4, title="Has rating")
        same = issue(5, title="Nothing to do")
        comments = {4: [human_comment(7), triage_comment(40, edit, seen=7)],
                    5: [triage_comment(50, same, seen=0)]}
        self.run_fetch([login, move, old, edit, same], comments, milestones=MILESTONES,
                       labels=REPO_LABELS, **state)
        self.rate({1: dict(milestone="M1 · Old name"),  # GitHub's title, renamed in ratings.json
                   2: dict(importance="medium", urgency="high", due="2026-12-24", size="S", milestone="M2 · Next"),
                   3: dict(importance="low", urgency="low", size="S", verdict="close", verdict_why="nobody asked",
                           reopen_when="a user asks"),
                   4: dict(importance="medium", importance_why="less than we thought"),
                   5: {}},
                  milestones=[stage("M1 · New name", 1, description="first", due="2026-12-31"),
                              stage("Done", 2, close=True),
                              stage("M2 · Next", None, description="next", due="2027-01-31")],
                  replaces=["priority: P2"])

    def rate(self, ratings, milestones=None, replaces=None, scheme=None):
        data = self.stored("ratings.json")
        data["ratings"] = {str(n): dict(RATING, **r) for n, r in ratings.items()}
        if milestones is not None:
            data["milestones"] = milestones
        if scheme is not None:
            data["scheme"] = scheme
        if replaces is not None:
            data["scheme"]["replaces"] = replaces
        self.save("ratings.json", data)
        self.clear_log()

    def save(self, name, data):
        with open(os.path.join(self.out, name), "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)

    def clear_log(self):
        open(self.log, "w").close()

    def apply(self, approved=None, cwd=None):
        cmd = [sys.executable, SCRIPT, "apply", "--dir", self.out, "--pause", "0"]
        done = subprocess.run(cmd + (["--approved", approved] if approved else []), capture_output=True,
                              env=self.env(), check=False, cwd=cwd)
        self.code, self.err = done.returncode, done.stderr.decode("utf-8")
        return done.stdout.decode("utf-8")

    def listing(self):
        out = self.apply()
        self.assertEqual(self.code, 0, out + self.err)
        found = ID.search(out)
        self.assertTrue(found, out)
        return out, found.group(1)

    def approve(self):
        out = self.apply(self.listing()[1])
        return out

    def calls(self):
        with open(self.log) as handle:
            return [json.loads(line) for line in handle]

    def writes(self):
        return [c for c in self.calls() if c["method"] != "GET"]

    def github(self):
        with open(self.state, encoding="utf-8") as handle:
            return json.load(handle)

    def end_state(self, keep_reason=True):
        """GitHub's state without ids and times, which differ between equivalent runs."""
        s = self.github()
        titles = {m["number"]: m["title"] for m in s["milestones"]}
        return {"labels": sorted((l["name"], l.get("color"), l.get("description") or "") for l in s["labels"]),
                "milestones": sorted((m["title"], m.get("description") or "", m.get("due_on"), m["state"])
                                     for m in s["milestones"]),
                "issues": sorted((i["number"], i.get("state"), i.get("state_reason") if keep_reason else None,
                                  sorted(l["name"] for l in i["labels"]),
                                  titles.get((i.get("milestone") or {}).get("number")),
                                  [c["body"] for c in s["comments"].get(str(i["number"]), [])])
                                 for i in s["issues"])}

    def issue_labels(self, number):
        item = [i for i in self.github()["issues"] if i["number"] == number][0]
        return sorted(l["name"] for l in item["labels"])

    def test_list_writes_nothing(self):
        self.scenario()
        out, _ = self.listing()
        self.assertEqual({c["method"] for c in self.calls()}, set())  # not even a GET: all data is in DIR
        for text in ('"importance: low"', "c5def5", "Never doing it would hardly matter", '"urgency: high"',
                     '"size: S"', '"M2 · Next"', "2027-01-31", '"M1 · Old name"', '"M1 · New name"', '"Done"',
                     '"priority: P2"', "**Triage 2026-12-17: Planned**", "eisenhower-triage:v1",
                     "less than we thought", "close as not planned", '"Login fails"',
                     'edit triage comment 40 by "maintainer"'):
            self.assertIn(text, out)
        self.assertNotIn("Nothing to do", out)  # issue 5 needs no change
        self.assertNotIn('"bug"', out)
        self.assertNotIn('"help wanted"', out)

    def test_summary_above_the_id(self):
        self.scenario()
        out, good = self.listing()
        lines = out.rstrip("\n").splitlines()
        self.assertEqual(lines[-1], "Change list id: " + good)
        self.assertEqual(lines[-2], "Summary: 3 labels created, 1 milestone created, 1 milestone updated, "
                                    "1 milestone closed, 4 commented, 4 relabelled, 1 moved, 1 closed")
        plan = {"labels": [], "create": [], "update": [], "close": [], "issues": [
            {"add": [], "remove": ["x"], "milestone": None, "comment": None, "close": None},
            {"add": ["y"], "remove": [], "milestone": None, "comment": {"body": "b"}, "close": None}]}
        self.assertEqual(triage.summary(plan), "Summary: 2 issues changed: 1 commented, 2 relabelled")
        issues, ratings = self.stored("issues.json"), self.stored("ratings.json")
        self.assertNotIn("Summary", triage.render(triage.build_plan(issues, ratings)))

    def test_wrong_id_writes_nothing(self):
        self.scenario()
        _, good = self.listing()
        bad = "%08x" % ((int(good, 16) + 1) % 2 ** 32)
        out = self.apply(bad)
        self.assertEqual(self.code, 1, out)
        self.assertNotIn(good, out + self.err)  # no id to retry with without asking the user
        self.assertEqual(self.writes(), [])
        self.assertNotIn("used", self.stored("issues.json"))

    def test_no_push_writes_nothing(self):
        self.scenario(push=False)
        out = self.apply()
        self.assertEqual(self.code, 0, out + self.err)
        self.assertIn("cannot be applied", out)
        self.assertIsNone(ID.search(out))
        issues, ratings = self.stored("issues.json"), self.stored("ratings.json")
        real = triage.list_id(triage.render(triage.build_plan(issues, ratings)))
        out = self.apply(real)
        self.assertEqual(self.code, 1, out)
        self.assertIn("push", out + self.err)
        self.assertEqual(self.writes(), [])

    def test_invalid_ratings_write_nothing(self):
        self.scenario()
        _, good = self.listing()
        data = self.stored("ratings.json")
        del data["ratings"]["2"]
        self.save("ratings.json", data)
        out = self.apply(good)
        self.assertEqual(self.code, 1, out)
        self.assertIn("#2", out)
        self.assertEqual(self.writes(), [])

    def test_foreign_labels_survive(self):
        self.scenario()
        self.approve()
        self.assertEqual(self.code, 0, self.err)
        self.assertEqual(self.issue_labels(1), ["bug", "help wanted", "importance: high", "size: M", "urgency: low"])
        self.assertEqual(self.issue_labels(4), ["importance: medium", "size: M", "urgency: low"])
        self.assertNotIn("PUT", {c["method"] for c in self.calls()})
        self.assertEqual([c["path"] for c in self.writes() if c["method"] == "DELETE"],
                         ["repos/o/n/issues/1/labels/priority%3A%20P2",
                          "repos/o/n/issues/3/labels/importance%3A%20medium",
                          "repos/o/n/issues/4/labels/importance%3A%20high"])

    def test_label_is_encoded(self):
        scheme = {"importance": {"high": "importance/high", "medium": "importance/medium"},
                  "urgency": {"high": "dringlich:jetzt", "low": "dringlich:später"},
                  "size": {"S": "Größe S"}, "replaces": []}
        one = issue(1, labels=["importance/high", "dringlich:später", "Größe S"])
        self.run_fetch([one], labels=["importance/high", "dringlich:später", "Größe S"])
        self.rate({1: dict(importance="medium", urgency="high", due="2026-12-20", size="S")}, scheme=scheme)
        out = self.approve()
        self.assertEqual(self.code, 0, out + self.err)
        removed = [c["path"] for c in self.writes() if c["method"] == "DELETE"]
        self.assertEqual(sorted(removed), ["repos/o/n/issues/1/labels/dringlich%3Asp%C3%A4ter",
                                           "repos/o/n/issues/1/labels/importance%2Fhigh"])
        self.assertEqual(self.issue_labels(1), ["Größe S", "dringlich:jetzt", "importance/medium"])

    def test_labels_created_only_when_used_and_missing(self):
        scheme = json.loads(json.dumps(SCHEME))
        scheme["size"]["XL"] = "riesig"
        one, two = issue(1, labels=["Importance: High"]), issue(2, labels=[])
        self.run_fetch([one, two], labels=["Importance: High"])
        self.rate({1: {}, 2: dict(size="XL")}, scheme=scheme)
        out = self.approve()
        self.assertEqual(self.code, 0, out + self.err)
        created = [json.loads(c["body"]) for c in self.writes() if c["path"] == "repos/o/n/labels"]
        self.assertEqual(created, [
            {"name": "urgency: low", "color": "c5def5", "description": "Waiting costs nothing"},
            {"name": "size: M", "color": "ededed", "description": "One plan with a few tasks"},
            {"name": "riesig", "color": "ededed"}])
        added = {c["path"]: json.loads(c["body"]) for c in self.writes() if c["path"].endswith("/labels")
                 and "issues" in c["path"]}
        self.assertEqual(added["repos/o/n/issues/1/labels"], {"labels": ["urgency: low", "size: M"]})

    def test_order_and_methods(self):
        self.scenario()
        out = self.approve()
        self.assertEqual(self.code, 0, out + self.err)
        steps = [(c["method"], c["path"]) for c in self.calls()]
        self.assertEqual(steps, [
            ("POST", "repos/o/n/labels"), ("POST", "repos/o/n/labels"), ("POST", "repos/o/n/labels"),
            ("POST", "repos/o/n/milestones"), ("PATCH", "repos/o/n/milestones/1"),
            ("GET", "repos/o/n/issues/1"), ("POST", "repos/o/n/issues/1/labels"),
            ("DELETE", "repos/o/n/issues/1/labels/priority%3A%20P2"), ("POST", "repos/o/n/issues/1/comments"),
            ("GET", "repos/o/n/issues/2"), ("POST", "repos/o/n/issues/2/labels"), ("PATCH", "repos/o/n/issues/2"),
            ("POST", "repos/o/n/issues/2/comments"),
            ("GET", "repos/o/n/issues/3"), ("POST", "repos/o/n/issues/3/labels"),
            ("DELETE", "repos/o/n/issues/3/labels/importance%3A%20medium"),
            ("POST", "repos/o/n/issues/3/comments"), ("PATCH", "repos/o/n/issues/3"),
            ("GET", "repos/o/n/issues/4"), ("GET", "repos/o/n/issues/comments/40"),
            ("POST", "repos/o/n/issues/4/labels"),
            ("DELETE", "repos/o/n/issues/4/labels/importance%3A%20high"), ("PATCH", "repos/o/n/issues/comments/40"),
            ("GET", "repos/o/n/milestones/2"), ("PATCH", "repos/o/n/milestones/2")])
        bodies = [json.loads(c["body"]) if c["body"] else None for c in self.calls()]
        self.assertEqual(bodies[17], {"state": "closed", "state_reason": "not_planned"})
        self.assertEqual(bodies[24], {"state": "closed"})
        self.assertEqual(bodies[3], {"title": "M2 · Next", "description": "next", "due_on": "2027-01-31T12:00:00Z"})
        self.assertEqual(bodies[4], {"title": "M1 · New name"})
        self.assertEqual(bodies[11], {"milestone": 3})
        self.assertEqual(self.github()["milestones"][1]["state"], "closed")
        self.assertEqual(out.count("undo: "), 19 + 6)  # one per write, one per added label beyond the first
        self.assertIn("from the last one up", out)

    def test_comment_is_edited_in_place(self):
        self.scenario()
        before = [c for c in self.github()["comments"]["4"] if c["id"] == 40][0]["body"]
        self.approve()
        self.assertEqual(self.code, 0, self.err)
        comments = self.github()["comments"]["4"]
        self.assertEqual([c["id"] for c in comments], [7, 40])
        marker = triage.read_marker(comments[1]["body"])
        self.assertEqual((marker["importance"], marker["importance_why"], marker["seen"]),
                         ("medium", "less than we thought", 7))
        self.assertNotIn("milestone", marker)
        saved = [f for f in os.listdir(self.out) if f.startswith("undo-") and f.endswith(".json")]
        bodies = [json.load(open(os.path.join(self.out, f), encoding="utf-8")) for f in saved]
        self.assertIn({"body": before}, bodies)

    def test_comment_text(self):
        self.scenario()
        out, _ = self.listing()
        body = triage.visible_text(dict(RATING, importance="medium", urgency="high", due="2026-12-24", size="S",
                                        who="waiting", waiting_for="legal", recheck="2027-01-05",
                                        verdict="keep", verdict_why="demo"),
                                   ["importance: medium", "urgency: high", "size: S"], "2026-12-17")
        self.assertEqual(body.splitlines(), [
            "**Triage 2026-12-17: Now**", "",
            "- importance: medium · core",
            "- urgency: high · no date · due 2026-12-24",
            "- size: S",
            "- Waiting for: legal",
            "- Recheck on: 2027-01-05",
            "- Verdict: keep · demo"])
        self.assertIn("\n      **Triage 2026-12-17: Now**\n", out)  # issue 2, shown indented
        short = triage.visible_text(dict(RATING, verdict=None), ["P1", "wichtig:hoch", "S"], "2026-12-17")
        self.assertEqual(short.splitlines()[2:5], ["- Importance: P1 · core", "- wichtig:hoch · no date",
                                                   "- Size: S"])

    def meanwhile(self, change):
        """The listing, then someone else changes GitHub, then the yes."""
        self.scenario()
        _, good = self.listing()
        state = self.github()
        change(state, {i["number"]: i for i in state["issues"]})
        with open(self.state, "w") as handle:
            json.dump(state, handle)
        self.clear_log()
        return self.apply(good)

    def test_changed_meanwhile_is_skipped(self):
        def change(state, issues):
            issues[2]["title"] = "Move me, please"
            issues[3]["state"] = "closed"
        out = self.meanwhile(change)
        self.assertEqual(self.code, 1, out)
        touched = {c["path"] for c in self.writes()}
        self.assertFalse([p for p in touched if "/issues/2" in p or "/issues/3" in p], touched)
        self.assertIn("repos/o/n/issues/4/labels", touched)
        self.assertNotIn("repos/o/n/milestones/2", touched)  # #2 still sits in it
        self.assertIn("#2", out)
        self.assertIn("#3", out)
        self.assertIn('"Done"', out)
        self.assertEqual(self.github()["milestones"][1]["state"], "open")

    def test_each_kind_of_change_meanwhile_is_skipped(self):
        kinds = {"body": lambda s, i: i[4].update(body="new body"),
                 "label": lambda s, i: i[4]["labels"].append({"name": "bug"}),
                 "milestone": lambda s, i: i[4].update(milestone={"number": 1, "title": "M1 · Old name"}),
                 "comment": lambda s, i: s["comments"]["4"].append(human_comment(99)),
                 "triage comment edited": lambda s, i: s["comments"]["4"][1].update(body="**Triage edited by hand"),
                 "closed": lambda s, i: i[4].update(state="closed")}
        for name, change in kinds.items():
            with self.subTest(name):
                self.setUp()
                out = self.meanwhile(change)
                self.assertEqual(self.code, 1, out)
                self.assertFalse([c for c in self.writes() if "/issues/4" in c["path"]
                                  or "comments/40" in c["path"]], self.writes())
                self.assertIn("skipped #4", out)
                self.assertNotIn("repos/o/n/milestones/2", {c["path"] for c in self.writes()})  # held: a skip

    def test_timestamps_alone_are_no_change(self):
        out = self.meanwhile(lambda s, i: i[2].update(updated_at="2026-12-17T09:00:00Z"))
        self.assertEqual(self.code, 0, out + self.err)
        self.assertIn("repos/o/n/issues/2/labels", {c["path"] for c in self.writes()})

    def test_reference_from_our_comment_is_no_change(self):
        self.scenario()
        data = self.stored("ratings.json")
        data["ratings"]["1"]["importance_why"] = "blocks #2"  # GitHub bumps #2 when the comment lands
        self.save("ratings.json", data)
        out = self.approve()
        self.assertEqual(self.code, 0, out + self.err)
        self.assertIn("repos/o/n/issues/2/comments", {c["path"] for c in self.writes()})

    def test_milestone_with_open_issues_stays_open(self):
        def change(state, issues):
            state["issues"].append(dict(issue(9, title="Filed later"), milestone={"number": 2, "title": "Done"}))
        out = self.meanwhile(change)
        self.assertEqual(self.code, 1, out)
        self.assertNotIn(("PATCH", "repos/o/n/milestones/2"), [(c["method"], c["path"]) for c in self.writes()])
        self.assertIn('"Done"', out)
        self.assertIn("open issues or pull requests", out)

    def test_no_undo_file_for_a_step_that_never_ran(self):
        self.scenario(fail_on_write=1)
        out = self.approve()
        self.assertEqual(self.code, 1, out)
        self.assertEqual([f for f in os.listdir(self.out) if f.startswith("undo-")], [])

    def test_copied_marker_is_not_overwritten(self):
        one = issue(1)
        copied = dict(triage_comment(10, one), body="As noted:\n" + triage_comment(10, one)["body"])
        self.run_fetch([one], {1: [copied]})
        self.rate({1: {}})
        out = self.approve()
        self.assertEqual(self.code, 0, out + self.err)
        self.assertEqual([(c["method"], c["path"]) for c in self.writes()][-1], ("POST", "repos/o/n/issues/1/comments"))
        self.assertEqual(self.github()["comments"]["1"][0]["body"], copied["body"])

    def test_bad_pause_is_refused(self):
        self.scenario()
        for value in ("-1", "nan", "inf"):
            done = subprocess.run([sys.executable, SCRIPT, "apply", "--dir", self.out, "--pause", value],
                                  capture_output=True, env=self.env(), check=False)
            self.assertEqual(done.returncode, 2, value)

    def test_failed_read_did_not_reach_github(self):
        self.scenario(fail_get="repos/o/n/issues/2")
        out = self.approve()
        self.assertEqual(self.code, 1, out)
        self.assertIn("Not done", out)
        self.assertNotIn("reached GitHub", out)

    def test_list_shows_the_comment_exactly(self):
        self.scenario()
        listing, good = self.listing()
        self.apply(good)
        self.assertEqual(self.code, 0, self.err)
        body = self.github()["comments"]["2"][0]["body"]
        self.assertEqual([l for l in body.split("\n") if l != l.rstrip()], [])
        self.assertIn("\n".join(("      " + l) if l else "" for l in body.split("\n")), listing)

    def test_second_apply_with_same_id_writes_nothing(self):
        self.scenario()
        _, good = self.listing()
        self.apply(good)
        self.assertEqual(self.code, 0, self.err)
        count = len(self.writes())
        out = self.apply(good)
        self.assertEqual(self.code, 1, out)
        self.assertIn("fetch", out + self.err)
        self.assertEqual(len(self.writes()), count)
        self.apply()
        self.assertEqual(self.code, 1)

    def test_second_run_is_empty(self):
        self.scenario()
        out = self.approve()
        self.assertEqual(self.code, 0, out + self.err)
        again = self.run_cmd(today="2026-12-24")
        self.lines = [line for line in again.stdout.decode("utf-8").splitlines() if line.startswith("#")]
        self.assertEqual(self.states(), {1: "unchanged", 2: "unchanged", 4: "unchanged", 5: "unchanged"})
        self.clear_log()
        out = self.apply()
        self.assertEqual(self.code, 0, out + self.err)
        self.assertIn("Nothing to change", out)
        self.assertIsNone(ID.search(out))
        self.assertEqual(self.writes(), [])

    def test_stops_at_failure_then_resumes(self):
        self.scenario()
        self.approve()
        self.assertEqual(self.code, 0, self.err)
        clean_end = self.end_state()
        for write in (4, 1, 6, 9, 18):
            with self.subTest(write=write):
                self.setUp()
                self.scenario(fail_on_write=write)
                out = self.approve()
                self.assertEqual(self.code, 1, out)
                self.assertIn("Not done", out)
                self.assertIn(NEW_YES, out)
                before = len(self.writes())
                again = self.run_cmd()
                self.assertEqual(again.returncode, 0, again.stderr)
                self.assertNotIn("from GitHub", again.stdout.decode("utf-8"))  # our own writes are no hand change
                self.clear_log()
                out = self.approve()
                self.assertEqual(self.code, 0, out + self.err)
                self.assertTrue(before > 0)
                self.assertEqual(self.end_state(), clean_end)

    def test_unreadable_output_stops(self):
        self.scenario(garble_on_write=2)
        out = self.approve()
        self.assertEqual(self.code, 1, out)
        self.assertIn("Not done", out)
        self.assertEqual(len(self.writes()), 2)

    def test_answer_without_fields_stops(self):
        self.scenario(hollow_on_write=4)  # the milestone is created, but the answer has no number
        out = self.approve()
        self.assertEqual(self.code, 1, out + self.err)
        self.assertNotIn("Traceback", self.err)
        self.assertIn("Not done", out)
        self.assertIn('create milestone "M2 · Next"', out.split("Not done")[1])
        self.assertEqual(len(self.writes()), 4)

    def test_shell_characters_do_no_harm(self):
        nasty = "$(touch pwned1) `touch pwned2`; touch pwned3 ' \" \\ |"
        scheme = json.loads(json.dumps(SCHEME))
        scheme["urgency"]["low"] = "it's $(touch pwned4)"
        one = issue(1, title=nasty + "\nsecond line", labels=["bug"])
        self.run_fetch([one], labels=["bug"])
        snapshot = self.end_state()
        self.rate({1: dict(importance_why="a `$(touch pwned5)` b")}, scheme=scheme)
        out, good = self.listing()
        self.assertIn("pwned1", out)
        self.assertNotIn("\nsecond line", out)
        out = self.apply(good, cwd=self.tmp)
        self.assertEqual(self.code, 0, out + self.err)
        self.assertIn("it's $(touch pwned4)", self.issue_labels(1))
        undo = [line[len("undo: "):] for line in out.splitlines() if line.startswith("undo: ")]
        for command in reversed(undo):
            done = subprocess.run(["sh", "-c", command], env=self.env(), cwd=self.tmp, capture_output=True)
            self.assertEqual(done.returncode, 0, (command, done.stderr))
        self.assertEqual(self.end_state(), snapshot)
        self.assertFalse([f for f in os.listdir(self.tmp) if f.startswith("pwned")])

    def test_undo_lines_restore_everything(self):
        self.scenario()
        snapshot = self.end_state(keep_reason=False)
        out = self.approve()
        self.assertEqual(self.code, 0, out + self.err)
        undo = [line[len("undo: "):] for line in out.splitlines() if line.startswith("undo: ")]
        for command in reversed(undo):
            done = subprocess.run(["sh", "-c", command], env=self.env(), cwd=self.tmp, capture_output=True)
            self.assertEqual(done.returncode, 0, (command, done.stderr))
        self.assertEqual(self.end_state(keep_reason=False), snapshot)

    def test_marker_with_arrow_round_trips(self):
        one = issue(1)
        self.run_fetch([one])
        self.rate({1: dict(importance_why="a --> b <!-- c")})
        self.approve()
        self.assertEqual(self.code, 0, self.err)
        body = self.github()["comments"]["1"][0]["body"]
        self.assertEqual((body.count("-->"), body.count("<!--")), (1, 1))
        self.assertIn("a --&gt; b &lt;!-- c", body)  # the visible reason cannot open or close a comment
        self.run_cmd(today="2026-12-20")
        data = self.stored("issues.json")
        self.assertEqual(data["issues"][0]["triage_state"], "unchanged")
        self.assertEqual(data["issues"][0]["marker"]["importance_why"], "a --> b <!-- c")
        self.assertIn("Nothing to change", self.apply())

    def test_ctrl_c_says_what_is_left(self):
        self.scenario()
        _, good = self.listing()
        real, count = triage.gh, [0]

        def interrupted(method, path, body=None):
            if method != "GET":
                count[0] += 1
                if count[0] == 2:
                    raise KeyboardInterrupt
            return real(method, path, body)
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env()), mock.patch.object(triage, "gh", interrupted), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            triage.main(["apply", "--dir", self.out, "--approved", good, "--pause", "0"])
        self.assertNotEqual(stop.exception.code, 0)
        self.assertIn("Not done", out.getvalue())
        self.assertIn("urgency: high", out.getvalue().split("Not done")[1])
        self.assertIn(NEW_YES, out.getvalue())
        self.assertIn(os.path.join(self.out, "undo-%s.sh" % good), out.getvalue())
        self.assertEqual(len(self.writes()), 1)

    def test_own_interrupted_labels_are_no_correction(self):
        for write in (17, 18):  # #4: medium added, then high's removal or the comment fails
            with self.subTest(write=write):
                self.setUp()
                self.scenario(fail_on_write=write)
                self.approve()
                again = self.run_cmd()
                self.assertIn("#4\tunchanged", again.stdout.decode("utf-8"))

    def test_reopened_in_reused_dir_loses_its_verdict(self):
        for verdict in ("close", "done"):
            with self.subTest(verdict=verdict):
                self.setUp()
                self.scenario(fail_on_write=15)  # #3's comment is posted, its close fails
                if verdict == "done":
                    data = self.stored("ratings.json")
                    data["ratings"]["3"].update(verdict="done", verdict_why="shipped", reopen_when=None)
                    self.save("ratings.json", data)
                self.approve()
                self.assertEqual(self.code, 1)
                again = self.run_cmd()
                self.assertIn("#3\treopened", again.stdout.decode("utf-8"))
                kept = self.stored("ratings.json")["ratings"]["3"]
                self.assertEqual([kept[k] for k in ("verdict", "verdict_why", "reopen_when")], [None] * 3)
                out = self.apply()
                self.assertEqual(self.code, 1, out)  # Neither needs a fresh verdict
                self.assertIn("#3", out)

    def test_label_removed_by_hand_in_reused_dir_is_a_correction(self):
        self.scenario()
        state = self.github()
        five = [i for i in state["issues"] if i["number"] == 5][0]
        five["labels"] = [{"name": "urgency: low"}, {"name": "size: M"}]  # importance removed, none put back
        with open(self.state, "w") as handle:
            json.dump(state, handle)
        self.assertIn("#5\tcorrected", self.run_cmd().stdout.decode("utf-8"))

    def test_overrule_is_one_shot_and_done_closes_as_completed(self):
        self.scenario()
        state = self.github()
        five = [i for i in state["issues"] if i["number"] == 5][0]
        five["labels"] = [{"name": "importance: medium"}, {"name": "urgency: low"}, {"name": "size: M"}]
        with open(self.state, "w") as handle:
            json.dump(state, handle)
        self.run_cmd()
        data = self.stored("ratings.json")
        data["ratings"]["5"]["overrule"] = True
        data["ratings"]["4"].update(verdict="done", verdict_why="shipped in a1b2c3")
        self.save("ratings.json", data)
        out, good = self.listing()
        self.assertIn('#5 "Nothing to do"\n  - add labels: "importance: high"\n  - remove labels: "importance: medium"', out)
        self.assertIn("close as completed", out)
        self.apply(good)
        self.assertEqual(self.code, 0, self.err)
        closing = [json.loads(c["body"]) for c in self.writes() if c["path"] == "repos/o/n/issues/4" and c["body"]]
        self.assertIn({"state": "closed", "state_reason": "completed"}, closing)
        self.run_cmd()
        self.assertNotIn("overrule", self.stored("ratings.json")["ratings"]["5"])

    def test_skip_leaves_the_issue_alone(self):
        self.scenario()
        data = self.stored("ratings.json")
        data["ratings"]["1"]["skip"] = data["ratings"]["4"]["skip"] = True  # #1 sits in M1, which is renamed
        data["ratings"]["2"]["skip"] = False
        self.save("ratings.json", data)
        out, good = self.listing()
        for text in ('"Login fails"', '"Has rating"', "comment 40", '"priority: P2"'):
            self.assertNotIn(text, out)
        self.assertIn('"M1 · New name"', out)  # another open milestone's rename still applies
        out = self.apply(good)
        self.assertEqual(self.code, 0, out + self.err)
        touched = [c["path"] for c in self.calls()]
        self.assertFalse([p for p in touched if re.search(r"issues/(1|4)\b|comments/40", p)], touched)
        self.assertEqual(self.github()["milestones"][0]["title"], "M1 · New name")
        markers = [triage.read_marker(c["body"]) for cs in self.github()["comments"].values() for c in cs]
        self.assertFalse([m for m in markers if m and "skip" in m], markers)

    def test_skip_drops_labels_only_it_needed(self):
        self.scenario()
        data = self.stored("ratings.json")
        data["ratings"]["2"]["skip"] = True
        data["milestones"][1]["close"] = False  # #2 stays in "Done"
        self.save("ratings.json", data)
        out, _ = self.listing()
        self.assertNotIn('"urgency: high"', out)
        self.assertNotIn('"Move me"', out)
        self.assertIn('"size: S"', out)  # #3 still needs it

    def test_refetch_takes_what_changed_on_github(self):
        self.scenario()  # ratings.json renames M1 and moves #1 nowhere new, #2 into "M2 · Next"
        state = self.github()
        done = state["milestones"][1]
        done.update(title="Done, kept", description="by hand", due_on="2027-03-01T08:00:00Z")
        items = {i["number"]: i for i in state["issues"]}
        items[1]["milestone"] = None
        items[3]["milestone"] = {"number": 1, "title": "M1 · Old name"}
        with open(self.state, "w") as handle:
            json.dump(state, handle)
        again = self.run_cmd()
        out = again.stdout.decode("utf-8")
        self.assertEqual(again.returncode, 0, again.stderr)
        notes = [l for l in out.splitlines() if "from GitHub" in l]
        self.assertTrue(any("#1" in l for l in notes) and any("#3" in l for l in notes), out)
        self.assertTrue(any("Done, kept" in l for l in notes), out)
        ratings = self.stored("ratings.json")
        entry = [m for m in ratings["milestones"] if m["number"] == 2][0]
        self.assertEqual((entry["title"], entry["description"], entry["due"]), ("Done, kept", "by hand", "2027-03-01"))
        self.assertEqual(ratings["milestones"][0]["title"], "M1 · New name")  # unchanged on GitHub: the plan stays
        self.assertEqual(ratings["ratings"]["1"]["milestone"], None)
        self.assertEqual(ratings["ratings"]["3"]["milestone"], "M1 · New name")
        self.assertEqual(ratings["ratings"]["2"]["milestone"], "M2 · Next")
        plan = triage.build_plan(self.stored("issues.json"), ratings)
        self.assertEqual([c["number"] for c in plan["issues"] if c["milestone"]], [2])
        self.assertEqual([u["number"] for u in plan["update"]], [1])

    def test_refetch_without_previous_issues_takes_github(self):
        for previous in (None, "{not json"):
            with self.subTest(previous=previous):
                self.setUp()
                self.scenario()
                path = os.path.join(self.out, "issues.json")
                os.remove(path)
                if previous:
                    with open(path, "w") as handle:
                        handle.write(previous)
                again = self.run_cmd()
                self.assertEqual(again.returncode, 0, again.stderr)
                self.assertIn("from GitHub", again.stdout.decode("utf-8"))
                ratings = self.stored("ratings.json")
                self.assertEqual(ratings["milestones"][0]["title"], "M1 · Old name")
                self.assertEqual(ratings["ratings"]["2"]["milestone"], "Done")
                self.assertEqual(ratings["milestones"][-1]["title"], "M2 · Next")  # a new one is no GitHub value

    def test_hand_label_in_reused_dir_needs_a_new_rating(self):
        self.scenario()
        state = self.github()
        five = [i for i in state["issues"] if i["number"] == 5][0]
        five["labels"] = [{"name": "importance: medium"}, {"name": "urgency: low"}, {"name": "size: M"}]
        with open(self.state, "w") as handle:
            json.dump(state, handle)
        again = self.run_cmd()
        self.assertIn("#5\tcorrected", again.stdout.decode("utf-8"))
        out = self.apply()
        self.assertEqual(self.code, 1, out)
        self.assertIn("set by hand", out)
        data = self.stored("ratings.json")
        data["ratings"]["5"]["importance"] = "medium"
        self.save("ratings.json", data)
        self.listing()

    def test_every_stop_asks_for_a_new_yes(self):
        out = self.meanwhile(lambda s, i: i[2].update(title="Move me, please"))
        self.assertEqual(self.code, 1, out)
        self.assertIn(NEW_YES, out)
        self.setUp()
        self.scenario()
        _, good = self.listing()
        self.apply(good)
        again = self.apply(good)
        self.assertEqual(self.code, 1)
        self.assertIn(NEW_YES, again + self.err)

    def test_created_meanwhile_stops_with_a_hint(self):
        for name, change in (("label", lambda s, i: s["labels"].append(
                {"name": "importance: low", "color": "000000", "description": ""})),
                ("milestone", lambda s, i: s["milestones"].append(
                    {"number": 7, "title": "M2 · Next", "description": "", "due_on": None, "state": "open"}))):
            with self.subTest(name):
                self.setUp()
                out = self.meanwhile(change)
                self.assertEqual(self.code, 1, out)
                self.assertIn("FAILED at: create " + name, out)
                self.assertIn("probably created it meanwhile", out)

    def test_undo_lines_go_to_a_file(self):
        for fail in (None, 6):
            with self.subTest(fail=fail):
                self.setUp()
                self.scenario(**({"fail_on_write": fail} if fail else {}))
                _, good = self.listing()
                out = self.apply(good)
                path = os.path.join(self.out, "undo-%s.sh" % good)
                self.assertIn(path, out.split("undo: ")[-1])  # printed after the last undo line
                with open(path, encoding="utf-8") as handle:
                    lines = handle.read().splitlines()
                self.assertTrue(lines[0].startswith("# ") and "last line up" in lines[0], lines[0])
                printed = [l[len("undo: "):] for l in out.splitlines() if l.startswith("undo: ")]
                self.assertTrue(printed)
                self.assertEqual([l for l in lines if not l.startswith("#")], printed)

    def test_missing_gh_marks_nothing_used(self):
        self.scenario()
        _, good = self.listing()
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        done = subprocess.run([sys.executable, SCRIPT, "apply", "--dir", self.out, "--approved", good],
                              env=dict(self.env(), PATH=empty), capture_output=True, check=False)
        err = done.stderr.decode("utf-8")
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertNotIn("used", self.stored("issues.json"))


if __name__ == "__main__":
    unittest.main()
