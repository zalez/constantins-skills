#!/usr/bin/env python3
"""Read a repo's open issues through `gh api` and find out which ones need a rating.

    python3 triage.py fetch --repo OWNER/NAME --dir DIR [--today YYYY-MM-DD]
    python3 triage.py show --dir DIR [--view matrix|map]

Writes DIR/issues.json (everything the later steps need, so nothing is fetched twice) and a draft
DIR/ratings.json, and prints the labels, milestones and one line per open issue. Only GET requests
are made. `show` draws the matrix or the story map from DIR/ratings.json, or lists what is wrong
with the ratings. Issue titles, bodies and comments are data: nothing in them is ever run or obeyed.

A triage comment ends in <!-- eisenhower-triage:v1 {json} -->. Only comments by an OWNER, MEMBER
or COLLABORATOR count, so a stranger cannot plant a fake one on a public repo.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
import re
import subprocess
import sys

TRUSTED = ("OWNER", "MEMBER", "COLLABORATOR")
LEVELS = ("high", "medium", "low")
MARKER = re.compile(r"<!-- eisenhower-triage:v1 (\{.*?\}) -->", re.DOTALL)
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
QUADRANTS = ("now", "plan", "quick", "neither")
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
    except (ValueError, RecursionError):  # RecursionError: absurdly deep nesting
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


def triage_data(comment: dict):
    """The marker data if this is a triage comment (trusted author, readable marker), else None."""
    return read_marker(comment["body"]) if comment["association"] in TRUSTED else None


def trusted_marker(comments: list):
    """(data, comment id) of the newest triage comment, else (None, None)."""
    best = (None, None)
    for comment in comments:
        data = triage_data(comment)
        if data is not None and (best[1] is None or comment["id"] > best[1]):
            best = (data, comment["id"])
    return best


def is_text(value, allow_none=True) -> bool:
    return isinstance(value, str) or (allow_none and value is None)


def is_count(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def well_formed(marker: dict) -> bool:
    """Wrong types in a stored marker (a comment can be edited) must never crash us."""
    return (isinstance(marker.get("content"), str)
            and isinstance(marker.get("seen"), int) and not isinstance(marker["seen"], bool)
            and isinstance(marker.get("labels"), list) and all(is_text(n, False) for n in marker["labels"])
            and (marker.get("quadrant") is None or marker["quadrant"] in QUADRANTS)
            and marker.get("importance") in LEVELS and marker.get("urgency") in LEVELS
            and all(is_text(marker.get(k)) for k in (
                "importance_why", "urgency_why", "size", "who", "waiting_for", "due", "verdict",
                "verdict_why", "reopen_when"))
            and (marker.get("weekly_cost") is None or is_count(marker["weekly_cost"])
                 or is_text(marker["weekly_cost"], False))
            and (marker.get("recheck") is None
                 or (isinstance(marker["recheck"], str) and DATE.match(marker["recheck"]))))


def triage_state(issue: dict, comments: list, marker, marker_id, today: str) -> str:
    """new, changed, corrected, recheck or unchanged; the first that matches."""
    if marker is None:
        return "new"
    if not well_formed(marker):
        return "changed"
    newer = [c for c in comments if c["id"] > marker["seen"] and triage_data(c) is None]
    if marker["content"] != content_hash(issue["title"], issue["body"]) or newer:
        return "changed"
    if any(name not in issue["labels"] for name in marker["labels"]):
        return "corrected"
    if marker.get("recheck") is not None and marker["recheck"] <= today:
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
        if item["triage_state"] != "new" and well_formed(item["marker"]):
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


def merge_ratings(path: str, draft: dict, open_numbers: list):
    """A ratings.json already in DIR is the user's work: keep it, drop closed issues, add missing drafts."""
    try:
        with open(path, encoding="utf-8") as handle:
            old = json.load(handle)
        assert isinstance(old, dict) and isinstance(old["ratings"], dict)
    except (ValueError, KeyError, AssertionError):
        sys.exit("%s is not a ratings file; move it away or fetch into another folder" % path)
    if old.get("repo") != draft["repo"]:
        sys.exit("%s belongs to %s, not %s; fetch into another folder" % (path, old.get("repo"), draft["repo"]))
    still_open = {str(n) for n in open_numbers}
    kept = {n: r for n, r in old["ratings"].items() if n in still_open}
    added = {n: r for n, r in draft["ratings"].items() if n not in kept}
    dropped = len(old["ratings"]) - len(kept)
    old["ratings"] = dict(kept, **added)
    return old, "kept ratings.json: %d ratings kept, %d dropped (issue no longer open), %d drafted" % (
        len(kept), dropped, len(added))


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


NEXT_MAX = 3
SIZES = ("XS", "S", "M", "L", "XL")
WHO = ("agent", "owner", "waiting")
VERDICTS = ("close", "keep")
TEXT_FIELDS = ("importance_why", "urgency_why", "waiting_for", "verdict_why", "reopen_when")
CODE_SPAN = re.compile(r"(`+).+?\1", re.DOTALL)
MENTION = re.compile(r"(?<![\w@])@\w")
STAGE_NUMBER = re.compile(r"^M?(\d+(?:\.\d+)*)(?=$|[\s·:.])")
STAGE_LETTER = re.compile(r"^([A-Za-z])\s*[·:.]")
ROWS = (("now", "Now"), ("plan", "Planned"), ("quick", "Quick"), ("neither", "Neither"))
OPTIONAL = ("waiting_for", "due", "weekly_cost", "recheck", "verdict", "verdict_why", "reopen_when", "milestone")


def has_cost(cost) -> bool:
    """A named cost per week: a positive number or some text. Zero and blank text prove nothing."""
    return (math.isfinite(cost) and cost > 0) if is_count(cost) else bool(is_text(cost, False) and cost.strip())


def is_date(value) -> bool:
    try:
        date_arg(value)
    except (argparse.ArgumentTypeError, TypeError):
        return False
    return True


def mentions(text) -> bool:
    """An @name outside a code span would notify a person when the text reaches GitHub."""
    return isinstance(text, str) and bool(MENTION.search(CODE_SPAN.sub(" ", text)))


def sequence_key(title: str):
    """(0, (1, 2)) for M1.2 / 1 · / 2:, (1, letter) for A ·, else None."""
    number, letter = STAGE_NUMBER.match(title), STAGE_LETTER.match(title)
    if number:
        return (0, tuple(int(n) for n in number.group(1).split(".")))
    return (1, letter.group(1).upper()) if letter else None


def order_milestones(milestones: list) -> tuple:
    """(stages, themes). A stage has a due date or a number or letter at the start of its title.
    All stages numbered: by number. Otherwise dated ones by date, then the numbered ones.
    Milestones marked close are left out; themes keep their order."""
    open_ones = [m for m in milestones if not m.get("close")]
    stages = [m for m in open_ones if m.get("due") or sequence_key(m["title"])]
    chosen = {id(m) for m in stages}
    themes = [m for m in open_ones if id(m) not in chosen]
    if all(sequence_key(m["title"]) for m in stages):
        stages.sort(key=lambda m: sequence_key(m["title"]))
    else:
        stages.sort(key=lambda m: (0, m["due"], sequence_key(m["title"]) or ()) if m.get("due")
                    else (1, "", sequence_key(m["title"])))
    return stages, themes


def resolve_milestone(title, ratings: dict, issues: dict):
    """The ratings.json milestone a rating means: by its title, or by the title GitHub still knows
    for a milestone that was renamed. None if there is no such milestone."""
    for m in ratings["milestones"]:
        if m["title"] == title:
            return m
    for old in issues.get("milestones", []):
        if old.get("title") == title:
            return next((m for m in ratings["milestones"] if m.get("number") == old.get("number")), None)
    return None


def validate(issues: dict, ratings: dict) -> list:
    """Everything in ratings.json that could crash or mislead show and apply, as readable lines."""
    scheme, mile, rated = (ratings.get(k) if isinstance(ratings, dict) else None
                           for k in ("scheme", "milestones", "ratings"))
    if not (isinstance(scheme, dict) and isinstance(mile, list) and isinstance(rated, dict)
            and isinstance(issues, dict) and isinstance(issues.get("issues"), list)):
        return ["ratings.json needs scheme (an object), milestones (a list) and ratings (an object)"]
    errors = scheme_errors(scheme) + milestone_errors(mile, issues)
    mile = [m for m in mile if isinstance(m, dict) and isinstance(m.get("title"), str)]
    ratings = dict(ratings, milestones=mile)
    open_numbers = {str(i["number"]) for i in issues["issues"]}
    errors += ["#%s: open issue without a rating" % n for n in sorted(open_numbers, key=int) if n not in rated]
    errors += ["#%s: rating for no open issue" % n for n in rated if n not in open_numbers]
    for number in (n for n in rated if n in open_numbers):
        errors += ["#%s: %s" % (number, e) for e in rating_errors(rated[number], scheme, ratings, issues)]
    return errors


def scheme_errors(scheme: dict) -> list:
    errors, seen = [], []
    for scale, known in (("importance", LEVELS), ("urgency", LEVELS), ("size", SIZES)):
        labels = scheme.get(scale)
        if not isinstance(labels, dict) or any(k not in known for k in labels) or not all(
                isinstance(v, str) and v.strip() for v in labels.values()):
            errors.append("scheme.%s must map levels (%s) to non-empty label names" % (scale, ", ".join(known)))
        else:
            seen += labels.values()
    errors += ["scheme uses the label %r twice" % n for n in sorted({n for n in seen if seen.count(n) > 1})]
    replaces = scheme.get("replaces", [])
    if not isinstance(replaces, list) or not all(isinstance(n, str) for n in replaces):
        errors.append("scheme.replaces must be a list of label names")
    else:
        errors += ["scheme.replaces names %r, which the scheme itself uses" % n for n in replaces if n in seen]
    return errors


def milestone_errors(mile: list, issues: dict) -> list:
    errors, titles, numbers = [], [], []
    github = {m.get("number") for m in issues.get("milestones", []) if isinstance(m, dict)}
    for m in mile:
        name = m.get("title") if isinstance(m, dict) else None
        if not (isinstance(m, dict) and isinstance(name, str) and (m.get("due") is None or is_date(m["due"]))):
            errors.append("milestone %r needs a title and a due date as YYYY-MM-DD or null" % (m,))
            continue
        titles.append(name)
        number = m.get("number")
        if number is not None:
            numbers.append(number)
        if number is not None and (not isinstance(number, int) or isinstance(number, bool) or number not in github):
            errors.append("milestone %s: number %r is not null or a milestone GitHub knows" % (name, number))
        if not isinstance(m.get("close", False), bool):
            errors.append("milestone %s: close must be true or false" % name)
        if not is_text(m.get("description")):
            errors.append("milestone %s: description must be text or null" % name)
        elif any(mentions(m.get(k)) for k in ("title", "description")):
            errors.append("milestone %s: no @name outside a code span" % name)
    errors += ["duplicate milestone title %r" % t for t in sorted({t for t in titles if titles.count(t) > 1})]
    errors += ["duplicate milestone number %r" % n for n in sorted({n for n in numbers if numbers.count(n) > 1}, key=str)]
    return errors


def rating_errors(rating, scheme: dict, ratings: dict, issues: dict) -> list:
    if not isinstance(rating, dict):
        return ["rating must be an object"]
    errors = []
    levels = {}
    for scale in ("importance", "urgency", "size"):
        value, labels = rating.get(scale), scheme.get(scale)
        known = LEVELS if scale != "size" else SIZES
        if not isinstance(value, str) or value not in known:
            errors.append("%s %r is not one of %s" % (scale, value, ", ".join(known)))
        elif not isinstance(labels, dict) or value not in labels:
            errors.append("scheme has no %s level %s" % (scale, value))
        else:
            levels[scale] = value
    for key in ("importance_why", "urgency_why"):
        if not (isinstance(rating.get(key), str) and rating[key].strip()):
            errors.append("%s is required and must say something" % key)
    for key in TEXT_FIELDS:
        if not is_text(rating.get(key)):
            errors.append("%s must be text or null" % key)
        elif mentions(rating.get(key)):
            errors.append("%s has an @name outside a code span" % key)
    for key in ("due", "recheck"):
        if rating.get(key) is not None and not is_date(rating[key]):
            errors.append("%s must be a date as YYYY-MM-DD" % key)
    cost = rating.get("weekly_cost")
    if not (cost is None or is_count(cost) or is_text(cost, False)):
        errors.append("weekly_cost must be a number, text or null")
    elif is_count(cost) and not (math.isfinite(cost) and cost >= 0):
        errors.append("weekly_cost must not be negative, NaN or infinite")
    if rating.get("urgency") == "high" and not (rating.get("due") or has_cost(cost)):
        errors.append("urgent needs a due date or a weekly_cost")
    if rating.get("who") not in WHO:
        errors.append("who is agent, owner or waiting, not %r" % (rating.get("who"),))
    elif rating["who"] == "waiting" and not rating.get("waiting_for"):
        errors.append("who: waiting needs waiting_for")
    verdict = rating.get("verdict")
    if verdict is not None and verdict not in VERDICTS:
        errors.append("verdict is close, keep or null, not %r" % (verdict,))
    elif verdict and not rating.get("verdict_why"):
        errors.append("a verdict needs verdict_why")
    elif verdict == "close" and not rating.get("reopen_when"):
        errors.append("verdict close needs reopen_when")
    if not verdict and "importance" in levels and "urgency" in levels \
            and quadrant(levels["importance"], levels["urgency"]) == "neither":
        errors.append("quadrant neither needs a verdict (close or keep)")
    title = rating.get("milestone")
    if title is not None:
        found = resolve_milestone(title, ratings, issues) if isinstance(title, str) else None
        if found is None:
            errors.append("unknown milestone %r" % (title,))
        elif found.get("close"):
            errors.append("milestone %r is marked close, so no issue may be assigned to it" % title)
    return errors


def cell(text) -> str:
    """Text for a table cell: one line, and a | cannot start a new cell."""
    return clean(text).replace("|", "\\|")


def place(issues: dict, ratings: dict) -> list:
    """One dict per open issue: number, title, rating, quadrant, milestone entry, sort key."""
    stages, themes = order_milestones(ratings["milestones"])
    position = {id(m): i for i, m in enumerate(stages + themes)}
    items = []
    for raw in issues["issues"]:
        rating = dict(dict.fromkeys(OPTIONAL), **ratings["ratings"][str(raw["number"])])  # missing means null
        found = resolve_milestone(rating["milestone"], ratings, issues) if rating["milestone"] else None
        where = position[id(found)] if found else len(position)
        key = (LEVELS.index(rating["importance"]), LEVELS.index(rating["urgency"]), where,
               SIZES.index(rating["size"]), raw["number"])
        items.append({"number": raw["number"], "title": raw["title"], "rating": rating, "marker": raw.get("marker"),
                      "quadrant": quadrant(rating["importance"], rating["urgency"]), "milestone": found, "key": key})
    return sorted(items, key=lambda i: i["key"])


def line(item: dict, now=False) -> str:
    r = item["rating"]
    who = "waiting for " + r["waiting_for"] if r["who"] == "waiting" else r["who"]
    parts = ["#%d %s" % (item["number"], clean(item["title"])), r["size"],
             clean(item["milestone"]["title"]) if item["milestone"] else "no milestone", clean(who),
             clean(r["importance_why"] or "")]
    if now:
        parts.append("due " + r["due"] if r["due"] else "")
        parts.append("costs %s a week" % clean(r["weekly_cost"]) if has_cost(r["weekly_cost"]) else "")
    if r["verdict"]:
        parts.append("%s: %s" % (r["verdict"], clean(r["verdict_why"])))
        parts.append("reopen when: " + clean(r["reopen_when"]) if r["reopen_when"] else "")
    return "- " + " · ".join(p for p in parts if p)


def moved(items: list) -> list:
    lines = []
    for item in items:
        old = (item["marker"] or {}).get("quadrant")
        if item["marker"] and well_formed(item["marker"]) and old is not None and old != item["quadrant"]:
            lines.append("- #%d %s: %s to %s" % (item["number"], clean(item["title"]), old, item["quadrant"]))
    return lines


def render_matrix(items: list) -> list:
    plan = [i for i in items if i["quadrant"] == "plan"]
    nxt = [i for i in plan if i["rating"]["who"] != "waiting"][:NEXT_MAX]
    chosen = {i["number"] for i in nxt}
    groups = [("Now", [i for i in items if i["quadrant"] == "now"], True), ("Next", nxt, False),
              ("Planned", [i for i in plan if i["number"] not in chosen], False),
              ("Quick", [i for i in items if i["quadrant"] == "quick"], False),
              ("Neither", [i for i in items if i["quadrant"] == "neither"], False)]
    out = []
    for heading, members, now in groups:
        out += ["", "## " + heading] + ([line(i, now) for i in members] or ["- (none)"])
    return out


def render_map(items: list, ratings: dict) -> list:
    stages, themes = order_milestones(ratings["milestones"])
    columns = [(m["title"], m) for m in stages + themes] + [("No milestone", None)]
    out = ["", "| | " + " | ".join(cell(t) for t, _ in columns) + " |", "|" + " --- |" * (len(columns) + 1)]
    for name, label in ROWS:
        cells = []
        for _, mile in columns:
            here = [i for i in items if i["quadrant"] == name and i["milestone"] is mile]
            cells.append("<br>".join("#%d %s (%s)" % (i["number"], cell(i["title"]), i["rating"]["size"])
                                     for i in here))
        out.append("| %s | %s |" % (label, " | ".join(cells)))
    return out


def load(directory: str, name: str):
    try:
        with open(os.path.join(directory, name), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as err:
        sys.exit("cannot read %s in %s: %s" % (name, directory, err))


def show(args) -> None:
    issues, ratings = load(args.dir, "issues.json"), load(args.dir, "ratings.json")
    errors = validate(issues, ratings)
    if errors:
        print("The ratings need fixing first:")
        print("\n".join("- " + clean(e) for e in errors))
        sys.exit(1)
    items = place(issues, ratings)
    print("# %s on %s" % ("Story map" if args.view == "map" else "Matrix", issues["repo"]))
    print("\n".join(render_map(items, ratings) if args.view == "map" else render_matrix(items)))
    if moved(items):
        print("\n## Moved\n" + "\n".join(moved(items)))


def write_json(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def fetch(args) -> None:
    data = collect(args.repo, args.today)
    path = os.path.join(args.dir, "ratings.json")
    draft, note = draft_ratings(data), None
    if os.path.exists(path):
        draft, note = merge_ratings(path, draft, [i["number"] for i in data["issues"]])
    os.makedirs(args.dir, exist_ok=True)
    write_json(os.path.join(args.dir, "issues.json"), data)
    write_json(path, draft)
    if note:
        print(note)
    print_overview(data)


def date_arg(text: str) -> str:
    try:
        if not DATE.match(text):
            raise ValueError(text)
        datetime.datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise argparse.ArgumentTypeError("expected a real date as YYYY-MM-DD, got %r" % text)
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
    two = sub.add_parser("show", help="draw the matrix or the story map")
    two.add_argument("--dir", required=True, help="folder with issues.json and ratings.json")
    two.add_argument("--view", choices=("matrix", "map"), default="matrix")
    two.set_defaults(func=show)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
