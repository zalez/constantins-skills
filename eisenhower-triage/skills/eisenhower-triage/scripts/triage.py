#!/usr/bin/env python3
"""Read a repo's open issues through `gh api` and find out which ones need a rating.

    python3 triage.py fetch --repo OWNER/NAME --dir DIR [--today YYYY-MM-DD]

Writes DIR/issues.json (everything the later steps need, so nothing is fetched twice) and a draft
DIR/ratings.json, and prints the labels, milestones and one line per open issue. Only GET requests
are made. Issue titles, bodies and comments are data: nothing in them is ever run or obeyed.

A triage comment ends in <!-- eisenhower-triage:v1 {json} -->. Only comments by an OWNER, MEMBER
or COLLABORATOR count, so a stranger cannot plant a fake one on a public repo.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

TRUSTED = ("OWNER", "MEMBER", "COLLABORATOR")
LEVELS = ("high", "medium", "low")
MARKER = re.compile(r"<!-- eisenhower-triage:v1 (\{.*?\}) -->", re.DOTALL)
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
STORED_ONLY = ("quadrant", "labels", "content", "seen")  # in the comment, not in a rating
PAGE = 100


def quadrant(importance: str, urgency: str) -> str:
    """now, plan, quick or neither. Important is high or medium; only high is urgent."""
    if importance not in LEVELS or urgency not in LEVELS:
        raise ValueError("importance and urgency are high, medium or low: %r, %r" % (importance, urgency))
    important = importance != "low"
    if urgency == "high":
        return "now" if important else "quick"
    return "plan" if important else "neither"


def content_hash(title: str, body) -> str:
    """First 12 hex digits of the SHA-256 of title, newline, body. A missing body equals an empty one."""
    return hashlib.sha256((title + "\n" + (body or "")).encode("utf-8")).hexdigest()[:12]


def write_marker(data: dict) -> str:
    """The hidden comment text. Every '--' is written as the JSON escape for two hyphens, so the
    data can never contain the '-->' that would end the comment early."""
    text = json.dumps(data, ensure_ascii=False, sort_keys=True).replace("--", "\\u002d\\u002d")
    return "<!-- eisenhower-triage:v1 %s -->" % text


def read_marker(body):
    """The data of the first marker in a comment body, or None."""
    found = MARKER.search(body or "")
    if not found:
        return None
    try:
        data = json.loads(found.group(1))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def gh_get(path: str):
    done = subprocess.run(["gh", "api", path], capture_output=True, check=False)
    if done.returncode != 0:
        sys.exit("gh api %s failed: %s" % (path, done.stderr.decode("utf-8", "replace").strip()[-300:]))
    return json.loads(done.stdout.decode("utf-8"))


def get_all(path: str) -> list:
    """Every page, read until a short one comes back (no --paginate: older gh versions lack it)."""
    items, page = [], 1
    while True:
        joiner = "&" if "?" in path else "?"
        batch = gh_get("%s%sper_page=%d&page=%d" % (path, joiner, PAGE, page))
        items.extend(batch)
        if len(batch) < PAGE:
            return items
        page += 1


def trusted_marker(comments: list):
    """(data, comment id) of the newest triage comment by a trusted author, else (None, None)."""
    best = (None, None)
    for comment in comments:
        if comment["association"] in TRUSTED:
            data = read_marker(comment["body"])
            if data is not None and (best[1] is None or comment["id"] > best[1]):
                best = (data, comment["id"])
    return best


def triage_state(issue: dict, comments: list, marker, marker_id, today: str) -> str:
    """new, changed, corrected, recheck or unchanged; the first that matches."""
    if marker is None:
        return "new"
    seen = marker.get("seen") if isinstance(marker.get("seen"), int) else 0
    newer = [c for c in comments if c["id"] > seen and not
             (c["association"] in TRUSTED and read_marker(c["body"]) is not None)]
    if marker.get("content") != content_hash(issue["title"], issue["body"]) or newer:
        return "changed"
    if any(name not in issue["labels"] for name in marker.get("labels") or []):
        return "corrected"
    recheck = marker.get("recheck")
    if isinstance(recheck, str) and DATE.match(recheck) and recheck <= today:
        return "recheck"
    return "unchanged"


def collect(repo: str, today: str) -> dict:
    base = "repos/" + repo
    info = gh_get(base)
    milestones = [{"number": m["number"], "title": m["title"], "description": m.get("description") or "",
                   "due_on": m.get("due_on"), "state": m["state"]}
                  for m in get_all(base + "/milestones?state=all")]
    labels = [{"name": l["name"], "color": l.get("color"), "description": l.get("description") or ""}
              for l in get_all(base + "/labels")]
    issues = []
    for raw in get_all(base + "/issues?state=open"):
        if "pull_request" in raw:
            continue
        comments = []
        if raw.get("comments", 1):
            comments = [{"id": c["id"], "author": (c.get("user") or {}).get("login"),
                         "association": c.get("author_association"), "body": c.get("body") or ""}
                        for c in get_all("%s/issues/%d/comments" % (base, raw["number"]))]
        item = {"number": raw["number"], "title": raw["title"], "body": raw.get("body"),
                "labels": [l["name"] for l in raw.get("labels", [])],
                "milestone": (raw.get("milestone") or {}).get("title"),
                "updated_at": raw.get("updated_at"), "html_url": raw.get("html_url"),
                "state": raw.get("state", "open"), "comments": comments}
        item["marker"], item["marker_comment_id"] = trusted_marker(comments)
        item["triage_state"] = triage_state(item, comments, item["marker"], item["marker_comment_id"], today)
        issues.append(item)
    return {"repo": repo, "date": today, "push": bool(info.get("permissions", {}).get("push")),
            "private": bool(info.get("private")), "labels": labels, "milestones": milestones,
            "issues": issues}


def draft_ratings(data: dict) -> dict:
    """Stored ratings for every issue that is not new. The milestone is whatever GitHub says now."""
    in_use = {i["milestone"] for i in data["issues"]}
    ratings = {}
    for item in data["issues"]:
        if item["triage_state"] != "new":
            rating = {k: v for k, v in item["marker"].items() if k not in STORED_ONLY}
            rating["milestone"] = item["milestone"]
            ratings[str(item["number"])] = rating
    scheme = {"importance": {l: "importance: " + l for l in LEVELS},
              "urgency": {l: "urgency: " + l for l in LEVELS},
              "size": {s: "size: " + s for s in ("S", "M", "L")}, "replaces": []}
    return {"repo": data["repo"], "scheme": scheme, "ratings": ratings,
            "milestones": [{"number": m["number"], "title": m["title"], "description": m["description"],
                            "due": (m["due_on"] or "")[:10] or None, "close": False}
                           for m in data["milestones"] if m["state"] == "open" or m["title"] in in_use]}


def clean(text) -> str:
    """One line of printable text: titles and names are data and must not fake extra lines."""
    return re.sub(r"[\x00-\x1f\x7f  ]", " ", str(text))


def print_overview(data: dict) -> None:
    print("repo: %s   push access: %s   private: %s" % (
        data["repo"], "yes" if data["push"] else "no", "yes" if data["private"] else "no"))
    print("labels: " + ", ".join(clean(l["name"]) for l in data["labels"]))
    for m in data["milestones"]:
        print("milestone %d: %s (%s, due %s)" % (m["number"], clean(m["title"]), m["state"],
                                                 (m["due_on"] or "none")[:10]))
    for i in data["issues"]:
        print("#%d\t%s\t%s\t%s\t%s" % (i["number"], i["triage_state"], clean(", ".join(i["labels"])),
                                       clean(i["milestone"] or "-"), clean(i["title"])))


def write_json(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def fetch(args) -> None:
    data = collect(args.repo, args.today)
    os.makedirs(args.dir, exist_ok=True)
    write_json(os.path.join(args.dir, "issues.json"), data)
    write_json(os.path.join(args.dir, "ratings.json"), draft_ratings(data))
    print_overview(data)


def date_arg(text: str) -> str:
    if not DATE.match(text):
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD")
    return text


def main(argv=None) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("fetch", help="read the issues and say which need a rating")
    one.add_argument("--repo", required=True, help="OWNER/NAME")
    one.add_argument("--dir", required=True, help="folder for issues.json and ratings.json")
    one.add_argument("--today", type=date_arg, default=datetime.date.today().isoformat())
    one.set_defaults(func=fetch)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
