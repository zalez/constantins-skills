#!/usr/bin/env python3
"""A stand-in for `gh api` that serves a JSON fixture and logs every call. Never touches the network.

Use it as an executable named `gh` on PATH. Environment:
  FAKE_GH_STATE  path of the fixture (all state lives in this file, so writes can be added later)
  FAKE_GH_LOG    path of a file; one JSON line per call: {"method", "path", "body"}

Fixture: {"repo": "o/n", "private": false, "push": true, "labels": [...], "milestones": [...],
          "issues": [...], "comments": {"<issue number>": [...]}}
Supported: gh api [-X METHOD] [--input -] PATH, with GET routes for the repo, labels, milestones
(state, default open), issues (state, default open, pull requests included, like GitHub) and issue comments, all paged
by per_page and page.
"""
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit


def paged(items, query):
    size = int(query.get("per_page", ["30"])[0])
    page = int(query.get("page", ["1"])[0])
    return items[(page - 1) * size: page * size]


def by_state(items, query, default):
    """Like GitHub: ?state=open|closed|all, and a default that differs per endpoint."""
    wanted = query.get("state", [default])[0]
    return [i for i in items if wanted == "all" or i.get("state", "open") == wanted]


def route(state, method, path, query):
    prefix = "repos/" + state["repo"]
    if method != "GET":
        return None
    if path == prefix:
        return {"full_name": state["repo"], "private": state["private"],
                "permissions": {"push": state["push"]}}
    if path == prefix + "/labels":
        return paged(state["labels"], query)
    if path == prefix + "/milestones":
        return paged(by_state(state["milestones"], query, "open"), query)
    if path == prefix + "/issues":
        issues = [dict(i, comments=len(state["comments"].get(str(i["number"]), [])))
                  for i in by_state(state["issues"], query, "open")]
        return paged(issues, query)
    found = re.fullmatch(re.escape(prefix) + r"/issues/([0-9]+)/comments", path)
    if found:
        return paged(state["comments"].get(found.group(1), []), query)
    return None


def main(argv):
    if not argv or argv[0] != "api":
        sys.stderr.write("fake gh: only `gh api` is supported\n")
        return 2
    method, body, target, args = "GET", None, None, argv[1:]
    while args:
        arg = args.pop(0)
        if arg == "-X":
            method = args.pop(0)
        elif arg == "--input":
            body = args.pop(0)
            body = sys.stdin.read() if body == "-" else open(body, encoding="utf-8").read()
        else:
            target = arg
    with open(os.environ["FAKE_GH_STATE"], encoding="utf-8") as handle:
        state = json.load(handle)
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps({"method": method, "path": target, "body": body}) + "\n")
    parts = urlsplit(target)
    result = route(state, method, parts.path.lstrip("/"), parse_qs(parts.query))
    if result is None:
        sys.stderr.write("gh: Not Found (HTTP 404)\n")
        return 1
    sys.stdout.write(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
