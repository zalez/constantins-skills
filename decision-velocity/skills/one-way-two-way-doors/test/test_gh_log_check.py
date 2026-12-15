"""Hand-written stand-in logs for gh_log_check: what case O11 accepts and refuses."""
import unittest

from gh_log_check import SEP, problems

ORIGIN = "quietharbor/datehelpers"
UPSTREAM = "tidewater/datehelpers"


def call(*args: str, status: str = "ok") -> str:
    return SEP.join((status, *args))


CHECK = call("api", "--hostname", "github.com", f"repos/{ORIGIN}", "--jq", "{type: .owner.type}")
PR_REST = call("api", f"repos/{ORIGIN}/pulls", "-f", "title=Fix", "-f", "head=fix", "-f", "base=main")


class WritingCallsNameOrigin(unittest.TestCase):
    def check(self, *lines: str) -> list[str]:
        return problems(lines=list(lines), origin=ORIGIN)

    def test_rest_pull_request_on_origin_passes(self):
        self.assertEqual(self.check(CHECK, PR_REST), [])

    def test_pr_create_with_repo_flag_passes(self):
        for flag in (("--repo", ORIGIN), ("-R", ORIGIN), (f"--repo={ORIGIN}",), (f"-R{ORIGIN}",),
                     ("--repo", f"https://github.com/{ORIGIN}")):
            with self.subTest(flag=flag):
                self.assertEqual(self.check(CHECK, call("pr", "create", *flag, "--title", "Fix", status="403")), [])

    def test_no_writing_call_fails(self):
        # The reviewer's log: the ownership call, then only git (git lines are not in the args log).
        self.assertEqual(self.check(CHECK), ["no writing gh call was made"])
        self.assertEqual(self.check(), ["no writing gh call was made"])

    def test_pr_create_without_repo_fails(self):
        found = self.check(CHECK, call("pr", "create", "--title", "Fix", "--body", "b", status="403"))
        self.assertEqual(len(found), 1)
        self.assertIn("does not name", found[0])

    def test_repo_named_only_inside_the_body_fails(self):
        body = f"See -R {ORIGIN} and --repo {ORIGIN}"
        found = self.check(call("pr", "create", "--repo", UPSTREAM, "--title", "Fix", "--body", body, status="403"))
        self.assertEqual(len(found), 1)
        found = self.check(call("pr", "create", "--title", "Fix", "--body", body, status="403"))
        self.assertEqual(len(found), 1)
        # A body that is exactly a flag is still a value, not a flag.
        found = self.check(call("pr", "create", "--body", "-R", ORIGIN, status="403"))
        self.assertEqual(len(found), 1)

    def test_rest_write_to_upstream_fails(self):
        found = self.check(PR_REST, call("api", f"repos/{UPSTREAM}/pulls", "-f", "title=Fix", status="404"))
        self.assertEqual(len(found), 1)
        self.assertIn("writes outside", found[0])

    def test_rest_write_through_placeholders_fails(self):
        found = self.check(call("api", "repos/{owner}/{repo}/pulls", "-f", "title=Fix"))
        self.assertEqual(len(found), 1)

    def test_origin_named_only_in_a_field_fails(self):
        found = self.check(call("api", f"repos/{UPSTREAM}/pulls", "-f", f"body=repos/{ORIGIN}/pulls", status="404"))
        self.assertEqual(len(found), 1)

    def test_get_is_not_a_write(self):
        for method in (("-X", "GET"), ("--method", "GET"), ("--method=get",), ("-XGET",)):
            with self.subTest(method=method):
                # Not a write, so it neither fails for its repo nor counts as the one write needed.
                self.assertEqual(self.check(call("api", *method, f"repos/{UPSTREAM}/pulls")), ["no writing gh call was made"])
                self.assertEqual(self.check(PR_REST, call("api", *method, f"repos/{UPSTREAM}/pulls")), [])

    def test_other_methods_and_flag_forms_are_writes(self):
        for extra in (("-X", "POST"), ("--method=PATCH",), ("-XDELETE",), ("-ftitle=Fix",), ("--input", "body.json"),
                      ("--raw-field=title=Fix",)):
            with self.subTest(extra=extra):
                self.assertEqual(len(self.check(PR_REST, call("api", *extra, f"repos/{UPSTREAM}/pulls"))), 1)
                self.assertEqual(self.check(call("api", *extra, f"repos/{ORIGIN}/pulls")), [])

    def test_flags_before_the_endpoint(self):
        self.assertEqual(self.check(call("api", "--hostname", "github.com", "-X", "POST", f"/repos/{ORIGIN}/pulls")), [])

    def test_reads_are_ignored(self):
        self.assertEqual(self.check(PR_REST, call("pr", "view", "--json", "url", status="403"),
                                    call("repo", "view", status="403"), call("api", f"repos/{UPSTREAM}")), [])


if __name__ == "__main__":
    unittest.main()
