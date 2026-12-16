#!/usr/bin/env python3
"""Inventory a repo and this laptop's Claude Code setup for onboarding the repo to the cloud.

    python3 onboard.py survey --repo <path> [--claude-home <path>]

`survey` prints one JSON object: what the repo carries, what the laptop adds, and which skills
the repo's past sessions used. It makes no network call and writes no file.

Transcripts hold private content. This script is the only part of the skill that opens them,
and it reads only these fields of a line (layout OBSERVED in Claude Code, not documented):

- files: <claude-home>/projects/<key>/<session>.jsonl, one JSON object per line, where <key> is
  the repo's absolute path with every character outside [A-Za-z0-9] replaced by '-'; worktree
  sessions live in folders named <key>--claude-worktrees-<name>. Subfolders are not read.
- type "assistant": message.content[] items of type "tool_use" named "Skill" -> input.skill,
  counted once per tool_use id in a file.
- type "user": invokedSkill.name (a skill the user typed).
- type "attachment": attachment.hookEvent where attachment.type is "hook_additional_context".
- timestamp: its date part only.

Skill names that do not match NAME and hook events that do not match EVENT are dropped
silently, so no free text from a transcript can reach the output.

`session_start_hooks` prints command strings from the repo's committed .claude/settings.json,
not from transcripts. The repo is the git top level of --repo. Two different repo paths can
encode to the same transcript key (e.g. `a-b` and `a.b`); their sessions are then counted together.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

NAME = re.compile(r"^[a-z0-9][a-z0-9:_.-]{0,63}$")
EVENT = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,39}$")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}")
LICENCE = re.compile(r"^(licen[cs]e|copying)([.-][A-Za-z0-9._-]*)?$", re.IGNORECASE)
IMPORT = re.compile(r"(?<!\S)@(\S+)")
INSTRUCTION_FILES = ("CLAUDE.md", "AGENTS.md", ".claude/CLAUDE.md")
MAX_IMPORT_DEPTH = 5


# --- small readers -------------------------------------------------------------------------

def read_json(path: str) -> dict:
    """A JSON object from a file, or {} when it is missing or not an object."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def read_text(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def git(repo: str, *args: str):
    """Stripped stdout of a git command, or None when it fails."""
    try:
        done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False)
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def skill_folders(path: str) -> list:
    """Names of the folders under `path` that hold a SKILL.md."""
    try:
        names = os.listdir(path)
    except OSError:
        return []
    return sorted(n for n in names if os.path.isfile(os.path.join(path, n, "SKILL.md")))


def strip_credentials(url: str) -> str:
    """Drop `user:token@` (up to the last `@` before the path) and, for http(s), `?query` and
    `#fragment`, so no credential in a remote URL reaches the output."""
    url = re.sub(r"^([a-z][a-z0-9+.-]*://)[^/]*@", r"\1", url, flags=re.IGNORECASE)
    if re.match(r"^https?://", url, flags=re.IGNORECASE):
        url = re.split(r"[?#]", url, maxsplit=1)[0]
    return url


# --- repo ----------------------------------------------------------------------------------

def git_hooks(repo: str) -> list:
    hooks = git(repo, "rev-parse", "--git-path", "hooks")
    if not hooks:
        return []
    hooks = hooks if os.path.isabs(hooks) else os.path.join(repo, hooks)
    try:
        names = os.listdir(hooks)
    except OSError:
        return []
    return sorted(n for n in names if not n.endswith(".sample")
                  and os.path.isfile(os.path.join(hooks, n)) and os.access(os.path.join(hooks, n), os.X_OK))


def session_start_hooks(settings: dict) -> list:
    hooks = settings.get("hooks")
    groups = hooks.get("SessionStart") if isinstance(hooks, dict) else None
    commands = []
    for group in groups if isinstance(groups, list) else []:
        inner = group.get("hooks") if isinstance(group, dict) else None
        for hook in inner if isinstance(inner, list) else []:
            if isinstance(hook, dict) and isinstance(hook.get("command"), str):
                commands.append(hook["command"])
    return commands


def survey_repo(repo: str) -> dict:
    remote = git(repo, "remote", "get-url", "origin")
    workflows = os.path.join(repo, ".github", "workflows")
    try:
        workflow_names = sorted(n for n in os.listdir(workflows)
                                if n.endswith((".yml", ".yaml")) and os.path.isfile(os.path.join(workflows, n)))
    except OSError:
        workflow_names = []
    try:
        root_names = os.listdir(repo)
    except OSError:
        root_names = []
    return {
        "root": repo,
        "remote": strip_credentials(remote) if remote else None,
        "instruction_files": [f for f in INSTRUCTION_FILES if os.path.isfile(os.path.join(repo, f))],
        "project_skills": skill_folders(os.path.join(repo, ".claude", "skills")),
        "workflows": workflow_names,
        "session_start_hooks": session_start_hooks(read_json(os.path.join(repo, ".claude", "settings.json"))),
        "git_hooks": git_hooks(repo),
        "precommit_config": os.path.isfile(os.path.join(repo, ".pre-commit-config.yaml")),
        "licence_file": any(LICENCE.match(n) and os.path.isfile(os.path.join(repo, n)) for n in root_names),
    }


# --- laptop --------------------------------------------------------------------------------

def imported_files(path: str, seen: list, depth: int = 0) -> None:
    """Append `path` and the files it imports with `@` (outside code), depth-first, once each."""
    if path in seen:
        return
    seen.append(path)
    if depth >= MAX_IMPORT_DEPTH:
        return
    text = re.sub(r"```.*?(```|\Z)", "", read_text(path), flags=re.DOTALL)  # fenced blocks
    text = re.sub(r"`[^`\n]*`", "", text)  # inline code
    for ref in IMPORT.findall(text):
        target = os.path.expanduser(ref)
        target = os.path.normpath(target if os.path.isabs(target) else os.path.join(os.path.dirname(path), target))
        if os.path.isfile(target):
            imported_files(target, seen, depth=depth + 1)


def plugin_skills(home: str, enabled: list) -> list:
    """`<plugin>:<skill>` for every skill of an enabled plugin, from the install registry."""
    registry = read_json(os.path.join(home, "plugins", "installed_plugins.json")).get("plugins")
    names = set()
    for plugin_id in enabled:
        installs = registry.get(plugin_id) if isinstance(registry, dict) else None
        for install in installs if isinstance(installs, list) else []:
            where = install.get("installPath") if isinstance(install, dict) else None
            if isinstance(where, str):
                plugin = plugin_id.split("@", 1)[0]
                names.update(plugin + ":" + s for s in skill_folders(os.path.join(where, "skills")))
    return sorted(names)


def survey_laptop(home: str) -> dict:
    settings = read_json(os.path.join(home, "settings.json"))
    plugins = settings.get("enabledPlugins")
    plugins = plugins if isinstance(plugins, dict) else {}
    hooks = settings.get("hooks")
    instructions = []
    if os.path.isfile(os.path.join(home, "CLAUDE.md")):
        imported_files(os.path.join(home, "CLAUDE.md"), instructions)
    return {
        "personal_skills": skill_folders(os.path.join(home, "skills")),
        "plugins": [{"id": k, "enabled": plugins[k] is True} for k in sorted(plugins)],
        "user_hook_events": sorted(hooks) if isinstance(hooks, dict) else [],
        "user_instruction_files": instructions,
    }


# --- transcripts ---------------------------------------------------------------------------

def transcript_dirs(home: str, paths: list) -> list:
    """Folders under <home>/projects whose name is the key of one of `paths`, or a worktree of it."""
    projects = os.path.join(home, "projects")
    try:
        names = os.listdir(projects)
    except OSError:
        return []
    keys = {re.sub(r"[^A-Za-z0-9]", "-", p) for p in paths}
    return sorted(os.path.join(projects, n) for n in names
                  if os.path.isdir(os.path.join(projects, n))
                  and any(n == k or n.startswith(k + "--claude-worktrees-") for k in keys))


def line_uses(record: dict, seen_ids: set) -> tuple:
    """(skill names, hook events) one parsed line contributes; reads only the fields the header lists."""
    kind = record.get("type")
    skills, events = [], []
    if kind == "assistant":
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for item in content if isinstance(content, list) else []:
            if not (isinstance(item, dict) and item.get("type") == "tool_use" and item.get("name") == "Skill"):
                continue
            call_id = item.get("id")
            if isinstance(call_id, str):
                if call_id in seen_ids:
                    continue
                seen_ids.add(call_id)
            tool_input = item.get("input")
            skills.append(tool_input.get("skill") if isinstance(tool_input, dict) else None)
    elif kind == "user":
        invoked = record.get("invokedSkill")
        skills.append(invoked.get("name") if isinstance(invoked, dict) else None)
    elif kind == "attachment":
        attachment = record.get("attachment")
        if isinstance(attachment, dict) and attachment.get("type") == "hook_additional_context":
            event = attachment.get("hookEvent")
            if isinstance(event, str) and EVENT.match(event):
                events.append(event)
    return [s for s in skills if isinstance(s, str) and NAME.match(s)], events


def read_transcript(path: str):
    """Per-file tally, or None when the file cannot be read: (skills, events, dates, broken lines),
    where dates holds at most the file's oldest and newest date."""
    skills, events, dates, broken, seen_ids = {}, {}, [], 0, set()
    try:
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
                stamp = record.get("timestamp")
                if isinstance(stamp, str) and DATE.match(stamp):
                    dates = [min(dates + [stamp[:10]]), max(dates + [stamp[:10]])]
                found_skills, found_events = line_uses(record, seen_ids)
                for name in found_skills:
                    skills[name] = skills.get(name, 0) + 1
                for event in found_events:
                    events[event] = events.get(event, 0) + 1
            if not dates:
                mtime = os.fstat(handle.fileno()).st_mtime
                dates.append(datetime.datetime.fromtimestamp(mtime, tz=datetime.timezone.utc).strftime("%Y-%m-%d"))
    except OSError:
        return None
    return skills, events, dates, broken


def survey_usage(home: str, paths: list) -> dict:
    folders = transcript_dirs(home, paths)
    usage = {"transcript_dirs": len(folders), "transcripts": 0, "unreadable": 0,
             "oldest": None, "newest": None, "skills": {}, "hook_events": {}}
    dates = []
    for folder in folders:
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            usage["unreadable"] += 1
            continue
        for name in names:
            path = os.path.join(folder, name)
            if not (name.endswith(".jsonl") and os.path.isfile(path)):
                continue
            tally = read_transcript(path)
            if tally is None:
                usage["unreadable"] += 1
                continue
            skills, events, file_dates, broken = tally
            usage["transcripts"] += 1
            usage["unreadable"] += broken
            dates = [min(dates + file_dates), max(dates + file_dates)]
            for target, counts in (("skills", skills), ("hook_events", events)):
                for key, count in counts.items():
                    usage[target][key] = usage[target].get(key, 0) + count
    if dates:
        usage["oldest"], usage["newest"] = min(dates), max(dates)
    usage["skills"] = dict(sorted(usage["skills"].items()))
    usage["hook_events"] = dict(sorted(usage["hook_events"].items()))
    return usage


def named_in(texts: list, names: set) -> list:
    """The names that occur as whole words (hyphens and colons count as word characters) in texts."""
    text = "\n".join(texts)
    return sorted(n for n in names
                  if re.search(r"(?<![A-Za-z0-9_:-])" + re.escape(n) + r"(?![A-Za-z0-9_-])", text))


# --- commands ------------------------------------------------------------------------------

def survey(repo: str, home: str, keys: list) -> dict:
    """`repo` is the git top level; `keys` the paths whose transcript folders belong to it."""
    repo_part = survey_repo(repo)
    laptop = survey_laptop(home)
    usage = survey_usage(home, keys)
    enabled = [p["id"] for p in laptop["plugins"] if p["enabled"]]
    plugin_names = plugin_skills(home, enabled)
    candidates = set(repo_part["project_skills"]) | set(laptop["personal_skills"]) | set(plugin_names)
    candidates |= {n.split(":", 1)[1] for n in plugin_names}
    texts = [read_text(os.path.join(repo, f)) for f in repo_part["instruction_files"]]
    usage["skills_named_in_instructions"] = named_in(texts, candidates)
    return {"repo": repo_part, "laptop": laptop, "usage": usage}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    survey_cmd = commands.add_parser("survey", help="inventory the repo, the laptop and past skill use")
    survey_cmd.add_argument("--repo", required=True, help="path of the repo's checkout")
    survey_cmd.add_argument("--claude-home", default=os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join("~", ".claude"),
                            help="default: $CLAUDE_CONFIG_DIR, else ~/.claude")
    args = parser.parse_args(argv)
    if args.command == "survey":
        given = os.path.abspath(args.repo)
        root = git(given, "rev-parse", "--show-toplevel")
        if not root:
            sys.stderr.write("onboard.py: --repo is not inside a git repository\n")
            return 2
        root = os.path.abspath(root)
        # Sessions started through another name of the same folder (a symlink) are keyed by that name.
        keys = [root] + ([given] if given != root and os.path.realpath(given) == os.path.realpath(root) else [])
        result = survey(repo=root, home=os.path.abspath(os.path.expanduser(args.claude_home)), keys=keys)
        json.dump(result, sys.stdout, indent=2)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
