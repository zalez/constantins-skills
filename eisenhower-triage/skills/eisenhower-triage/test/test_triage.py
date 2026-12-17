"""Fixtures are invented; the fake gh serves them, so no real GitHub call is ever made."""
import json
import os
import re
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
        self.issues[number] = {"number": number, "title": title, "state": "open", "milestone": milestone,
                               "marker": marker}
        self.rated[str(number)] = dict(RATING, milestone=milestone, **rating)

    def files(self):
        issues = {"repo": "o/n", "date": TODAY, "milestones": [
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
        self.assertEqual(cells[0][1:], ["M1 · First", "M2 · Second", "Code Health", "No milestone"])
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
        for text in ("`x`@bob", "a`x`@bob", "see .@bob", "/@bob", "@bob", "(@bob)", "a `b` c @d"):
            with self.subTest(text):
                self.assertTrue(triage.mentions(text), text)
        for text in ("user@example.org", "`@a` fine", "``@a``", "no mention", None):
            with self.subTest(text):
                self.assertFalse(triage.mentions(text), text)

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


if __name__ == "__main__":
    unittest.main()
