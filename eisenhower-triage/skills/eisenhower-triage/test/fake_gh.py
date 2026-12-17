#!/usr/bin/env python3
"""A stand-in for `gh api` that serves a JSON fixture, applies writes to it and logs every call.
Never touches the network.

Use it as an executable named `gh` on PATH. Environment:
  FAKE_GH_STATE  path of the fixture; all state lives in this file and writes change it
  FAKE_GH_LOG    path of a file; one JSON line per call: {"method", "path", "body", "exit"}

Fixture: {"repo": "o/n", "private": false, "push": true, "labels": [...], "milestones": [...],
          "issues": [...], "comments": {"<issue number>": [...]},
          "fail_on_write": N (optional: the Nth write fails with HTTP 502),
          "garble_on_write": N (optional: the Nth write succeeds but prints unreadable output),
          "hollow_on_write": N (optional: the Nth write succeeds but answers {}),
          "fail_get": PATH (optional: a GET of exactly this path fails with HTTP 502)}
Supported: gh api [-X METHOD] [--input FILE|-] [-f key=value] [-F key=typed] PATH.
GET: the repo, labels, milestones (state, default open), one milestone (with open_issues), issues
(state, default open, pull requests included, like GitHub), one issue, issue comments, one comment;
lists paged by per_page and page.
Writes behave like GitHub where it matters: POST labels to an issue adds, DELETE of a label the issue
lacks is 404, creating a label or milestone that exists is 422, every issue write bumps updated_at,
new comments get a higher id and the association OWNER and bump every issue they name as #N (as a
cross-reference does), closed issues drop out of state=open.
Any other route fails loudly (exit 3), so an unexpected request (a PUT, say) can never pass unseen.
"""
import json
import os
import re
import sys
from urllib.parse import parse_qs, unquote, urlsplit

UNKNOWN = object()


class GitHubError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def paged(items, query):
    size = int(query.get("per_page", ["30"])[0])
    page = int(query.get("page", ["1"])[0])
    return items[(page - 1) * size: page * size]


def by_state(items, query, default):
    """Like GitHub: ?state=open|closed|all, and a default that differs per endpoint."""
    wanted = query.get("state", [default])[0]
    return [i for i in items if wanted == "all" or i.get("state", "open") == wanted]


def find_label(labels, name):
    """GitHub compares label names without regard to case."""
    return next((l for l in labels if l["name"].lower() == name.lower()), None)


def serve_issue(state, item):
    """The milestone is looked up by number, so a renamed milestone shows its new title."""
    mile = item.get("milestone")
    if mile:
        mile = next((m for m in state["milestones"] if m["number"] == mile["number"]), mile)
    return dict(item, milestone=mile, comments=len(state["comments"].get(str(item["number"]), [])))


def bump(state, item):
    state["clock"] = state.get("clock", 0) + 1
    item["updated_at"] = "2026-12-17T13:%02d:%02dZ" % divmod(state["clock"], 60)


def with_counts(state, mile):
    """Like GitHub: a milestone carries its open and closed issue counts."""
    inside = [i for i in state["issues"] if (i.get("milestone") or {}).get("number") == mile["number"]]
    return dict(mile, open_issues=len([i for i in inside if i.get("state", "open") == "open"]),
                closed_issues=len([i for i in inside if i.get("state", "open") == "closed"]))


def find_issue(state, number):
    item = next((i for i in state["issues"] if i["number"] == int(number)), None)
    if item is None:
        raise GitHubError(404, "Not Found")
    return item


def find_comment(state, comment_id):
    for number, comments in state["comments"].items():
        for comment in comments:
            if comment["id"] == int(comment_id):
                return find_issue(state, number), comments, comment
    raise GitHubError(404, "Not Found")


def read_route(state, path, query):
    prefix = "repos/" + state["repo"]
    if path == prefix:
        return {"full_name": state["repo"], "private": state["private"], "permissions": {"push": state["push"]}}
    if path == prefix + "/labels":
        return paged(state["labels"], query)
    if path == prefix + "/milestones":
        return paged([with_counts(state, m) for m in by_state(state["milestones"], query, "open")], query)
    if path == prefix + "/issues":
        return paged([serve_issue(state, i) for i in by_state(state["issues"], query, "open")], query)
    found = re.fullmatch(re.escape(prefix) + r"/milestones/([0-9]+)", path)
    if found:
        mile = next((m for m in state["milestones"] if m["number"] == int(found.group(1))), None)
        if mile is None:
            raise GitHubError(404, "Not Found")
        return with_counts(state, mile)
    found = re.fullmatch(re.escape(prefix) + r"/issues/([0-9]+)", path)
    if found:
        return serve_issue(state, find_issue(state, found.group(1)))
    found = re.fullmatch(re.escape(prefix) + r"/issues/comments/([0-9]+)", path)
    if found:
        return find_comment(state, found.group(1))[2]
    found = re.fullmatch(re.escape(prefix) + r"/issues/([0-9]+)/comments", path)
    if found:
        return paged(state["comments"].get(found.group(1), []), query)
    return UNKNOWN


def label_routes(state, method, rest, body):
    if method == "POST" and rest == "labels":
        if find_label(state["labels"], body["name"]):
            raise GitHubError(422, "Validation Failed: already_exists")
        label = {"name": body["name"], "color": body.get("color", "ededed"), "description": body.get("description")}
        state["labels"].append(label)
        return label
    found = re.fullmatch(r"labels/([^/]+)", rest)
    if method == "DELETE" and found:
        label = find_label(state["labels"], unquote(found.group(1)))
        if label is None:
            raise GitHubError(404, "Not Found")
        state["labels"].remove(label)
        for item in state["issues"]:
            item["labels"] = [l for l in item["labels"] if l["name"].lower() != label["name"].lower()]
        return None
    return UNKNOWN


def milestone_routes(state, method, rest, body):
    miles = state["milestones"]
    if method == "POST" and rest == "milestones":
        if any(m["title"] == body["title"] for m in miles):
            raise GitHubError(422, "Validation Failed: already_exists")
        mile = {"number": max([m["number"] for m in miles] + [0]) + 1, "title": body["title"],
                "description": body.get("description"), "due_on": body.get("due_on"),
                "state": body.get("state", "open")}
        miles.append(mile)
        return mile
    found = re.fullmatch(r"milestones/([0-9]+)", rest)
    if not found or method not in ("PATCH", "DELETE"):
        return UNKNOWN
    mile = next((m for m in miles if m["number"] == int(found.group(1))), None)
    if mile is None:
        raise GitHubError(404, "Not Found")
    if method == "DELETE":
        miles.remove(mile)
        for item in state["issues"]:
            if (item.get("milestone") or {}).get("number") == mile["number"]:
                item["milestone"] = None
        return None
    if "title" in body and any(m["title"] == body["title"] and m is not mile for m in miles):
        raise GitHubError(422, "Validation Failed: already_exists")
    for key in ("title", "description", "due_on", "state"):
        if key in body:
            mile[key] = body[key]
    return mile


def issue_routes(state, method, rest, body):
    found = re.fullmatch(r"issues/([0-9]+)", rest)
    if method == "PATCH" and found:
        item = find_issue(state, found.group(1))
        if "milestone" in body:
            number = body["milestone"]
            mile = next((m for m in state["milestones"] if m["number"] == number), None)
            if number is not None and mile is None:
                raise GitHubError(422, "Validation Failed: milestone")
            item["milestone"] = {"number": mile["number"], "title": mile["title"]} if mile else None
        if "state" in body:
            item["state"] = body["state"]
            item["state_reason"] = body.get("state_reason", "reopened" if body["state"] == "open" else "completed")
        bump(state, item)
        return serve_issue(state, item)
    found = re.fullmatch(r"issues/([0-9]+)/labels", rest)
    if method == "POST" and found:
        item = find_issue(state, found.group(1))
        for name in body["labels"]:
            label = find_label(state["labels"], name)
            if label is None:
                label = {"name": name, "color": "ededed", "description": None}
                state["labels"].append(label)
            if not find_label(item["labels"], name):
                item["labels"].append({"name": label["name"]})
        bump(state, item)
        return item["labels"]
    found = re.fullmatch(r"issues/([0-9]+)/labels/([^/]+)", rest)
    if method == "DELETE" and found:
        item = find_issue(state, found.group(1))
        label = find_label(item["labels"], unquote(found.group(2)))
        if label is None:
            raise GitHubError(404, "Label does not exist")
        item["labels"].remove(label)
        bump(state, item)
        return item["labels"]
    found = re.fullmatch(r"issues/([0-9]+)/comments", rest)
    if method == "POST" and found:
        item = find_issue(state, found.group(1))
        new_id = max([c["id"] for cs in state["comments"].values() for c in cs] + [0]) + 1
        comment = {"id": new_id, "user": {"login": "maintainer"}, "author_association": "OWNER",
                   "body": body["body"]}
        state["comments"].setdefault(str(item["number"]), []).append(comment)
        bump(state, item)
        for named in re.findall(r"#([0-9]+)", body["body"]):
            other = next((i for i in state["issues"] if i["number"] == int(named)), None)
            if other is not None and other is not item:
                bump(state, other)
        return comment
    found = re.fullmatch(r"issues/comments/([0-9]+)", rest)
    if found and method in ("PATCH", "DELETE"):
        item, comments, comment = find_comment(state, found.group(1))
        if method == "DELETE":
            comments.remove(comment)
            bump(state, item)
            return None
        comment["body"] = body["body"]
        bump(state, item)
        return comment
    return UNKNOWN


def write_route(state, method, path, body):
    prefix = "repos/%s/" % state["repo"]
    if not path.startswith(prefix):
        return UNKNOWN
    rest = path[len(prefix):]
    for handler in (label_routes, milestone_routes, issue_routes):
        result = handler(state, method, rest, body or {})
        if result is not UNKNOWN:
            return result
    return UNKNOWN


def typed(value):
    """gh's -F: true, false, null and integers become JSON values."""
    if value in ("true", "false", "null"):
        return json.loads(value)
    return int(value) if re.fullmatch(r"-?[0-9]+", value) else value


def parse(args):
    method, body, target, fields = "GET", None, None, {}
    while args:
        arg = args.pop(0)
        if arg == "-X":
            method = args.pop(0)
        elif arg == "--input":
            name = args.pop(0)
            body = sys.stdin.read() if name == "-" else open(name, encoding="utf-8").read()
        elif arg in ("-f", "-F"):
            key, _, value = args.pop(0).partition("=")
            fields[key] = value if arg == "-f" else typed(value)
        elif arg.startswith("-"):
            raise GitHubError(0, "fake gh: unsupported flag " + arg)
        else:
            target = arg
    if fields:
        body = json.dumps(fields)
    return method, body, target


def main(argv):
    if not argv or argv[0] != "api":
        sys.stderr.write("fake gh: only `gh api` is supported\n")
        return 2
    method, body, target = parse(argv[1:])
    with open(os.environ["FAKE_GH_STATE"], encoding="utf-8") as handle:
        state = json.load(handle)
    parts = urlsplit(target)
    path, query = parts.path.lstrip("/"), parse_qs(parts.query)
    code, output, garble, hollow = 0, None, False, False
    if method != "GET":
        state["writes"] = state.get("writes", 0) + 1
        garble = state.get("garble_on_write") == state["writes"]
        hollow = state.get("hollow_on_write") == state["writes"]
    try:
        if (method != "GET" and state.get("fail_on_write") == state["writes"]) or (
                method == "GET" and state.get("fail_get") == path):
            raise GitHubError(502, "Server Error")
        result = read_route(state, path, query) if method == "GET" else write_route(
            state, method, path, json.loads(body) if body else None)
        if result is UNKNOWN:
            code = 3
            sys.stderr.write("fake gh: unknown route %s %s\n" % (method, target))
        elif result is not None:
            output = "<html>garbled" if garble else "{}" if hollow else json.dumps(result)
    except GitHubError as err:
        code = 1
        sys.stderr.write("gh: %s (HTTP %d)\n" % (err, err.status))
    if method != "GET":
        with open(os.environ["FAKE_GH_STATE"], "w", encoding="utf-8") as handle:
            json.dump(state, handle)
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps({"method": method, "path": target, "body": body, "exit": code}) + "\n")
    if output is not None:
        sys.stdout.write(output)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
