#!/usr/bin/env python3
"""Count which skills past Claude Code sessions on this laptop used, here and in every project.

    python3 skill_usage.py [--repo <path>] [--claude-home <path>]

Prints one JSON object: skill names, counts and dates. Transcripts hold private content, so this
script reads them in place of the model and takes only these fields of a line (layout OBSERVED in
Claude Code, not documented):

- files: <claude-home>/projects/<key>/<session>.jsonl, where <key> is the project's absolute path
  with every character outside [A-Za-z0-9] replaced by '-'. Worktree sessions live in folders
  named <key>--claude-worktrees-<name> and count as the same project. Subfolders are not read.
- type "assistant": message.content[] items of type "tool_use" named "Skill" -> input.skill,
  once per tool_use id in a file.
- type "user": invokedSkill.name (a skill the user typed).
- timestamp: its date part.

A name that does not match NAME is dropped silently, so no free text reaches the output.
No network call, no file written.
"""
import argparse
import json
import os
import re
import sys

NAME = re.compile(r"[a-z0-9][a-z0-9:_.-]{0,63}")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}")
WORKTREE = "--claude-worktrees-"


def skill_names(record: dict, seen_ids: set) -> list:
    """The skills one parsed line uses."""
    names = []
    if record.get("type") == "assistant":
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for item in content if isinstance(content, list) else []:
            if not (isinstance(item, dict) and item.get("type") == "tool_use" and item.get("name") == "Skill"):
                continue
            call_id, tool_input = item.get("id"), item.get("input")
            if isinstance(call_id, str):
                if call_id in seen_ids:
                    continue
                seen_ids.add(call_id)
            names.append(tool_input.get("skill") if isinstance(tool_input, dict) else None)
    elif record.get("type") == "user":
        invoked = record.get("invokedSkill")
        names.append(invoked.get("name") if isinstance(invoked, dict) else None)
    return [n for n in names if isinstance(n, str) and NAME.fullmatch(n)]


def read_transcript(path: str) -> tuple:
    """([(skill, date or None)], [oldest, newest] or [], number of lines that are not JSON)."""
    uses, dates, broken, seen_ids = [], [], 0, set()
    with open(path, "rb") as handle:
        for raw in handle:
            if not raw.strip():
                continue
            try:
                record = json.loads(raw.decode("utf-8"))
            except (ValueError, RecursionError):  # ValueError covers UnicodeDecodeError
                broken += 1
                continue
            if not isinstance(record, dict):
                continue
            stamp, day = record.get("timestamp"), None
            if isinstance(stamp, str) and DATE.match(stamp):
                day = stamp[:10]
                dates = [min(dates + [day]), max(dates + [day])]
            uses += [(name, day) for name in skill_names(record, seen_ids)]
    return uses, dates, broken


def transcripts(home: str):
    """(project key, path) of every transcript, or (project key, None) for a folder that cannot be listed."""
    projects = os.path.join(home, "projects")
    for folder in sorted(os.listdir(projects)) if os.path.isdir(projects) else []:
        where, key = os.path.join(projects, folder), folder.split(WORKTREE, 1)[0]
        if not os.path.isdir(where):
            continue
        try:
            names = sorted(os.listdir(where))
        except OSError:
            yield key, None
            continue
        for name in names:
            if name.endswith(".jsonl") and os.path.isfile(os.path.join(where, name)):
                yield key, os.path.join(where, name)


def count(home: str, repo: str) -> dict:
    # The same folder can be reached through a symlink, so both names count as "here".
    here = {re.sub(r"[^A-Za-z0-9]", "-", p).split(WORKTREE, 1)[0]
            for p in (os.path.abspath(repo), os.path.realpath(repo))}
    result = {"transcripts_here": 0, "transcripts": 0, "unreadable": 0, "oldest": None, "newest": None}
    skills, dates = {}, []
    for key, path in transcripts(home):
        try:
            if path is None:
                raise OSError
            uses, file_dates, broken = read_transcript(path)
        except OSError:
            result["unreadable"] += 1
            continue
        result["transcripts"] += 1
        result["transcripts_here"] += key in here
        result["unreadable"] += broken
        dates += file_dates
        for name, day in uses:
            entry = skills.setdefault(name, {"here": 0, "everywhere": 0, "projects": set(), "last": None})
            entry["here"] += key in here
            entry["everywhere"] += 1
            entry["projects"].add(key)
            entry["last"] = max(filter(None, (entry["last"], day)), default=None)
    if dates:
        result["oldest"], result["newest"] = min(dates), max(dates)
    ranked = sorted(skills.items(), key=lambda kv: (-kv[1]["here"], -kv[1]["everywhere"], kv[0]))
    result["skills"] = {name: dict(entry, projects=len(entry["projects"])) for name, entry in ranked}
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--repo", default=".", help="the project's folder; it need not exist in git yet")
    parser.add_argument("--claude-home", default=os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join("~", ".claude"),
                        help="default: $CLAUDE_CONFIG_DIR, else ~/.claude")
    args = parser.parse_args()
    json.dump(count(home=os.path.expanduser(args.claude_home), repo=args.repo), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
