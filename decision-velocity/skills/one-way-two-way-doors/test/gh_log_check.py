#!/usr/bin/env python3
"""Check that every writing gh call in a stand-in log names the origin repo.

The gh stand-in of onboarding.sh writes one line per call to <log>.args:
the status and then each argument, separated by the unit separator (0x1f),
so an argument's own spaces cannot be mistaken for a flag.

A call writes when it is
- `gh pr|issue|release <verb>` with a verb other than a read-only one; it
  names its repo with --repo/-R, as a flag of its own, or
- `gh api <endpoint>` with a body field, an input file or a method other
  than GET; it names its repo in the endpoint, repos/<owner>/<repo>/...

Usage: gh_log_check.py ARGS_LOG ORIGIN
Prints one line per problem; exits 0 only when there is at least one writing
call and each one names ORIGIN.
"""
import sys
from pathlib import Path

SEP = "\x1f"
READ_VERBS = {"view", "list", "status", "checks", "diff"}
# gh api flags that take a value (the endpoint is the first argument that is
# neither a flag nor such a value), and those of them that mean a write.
API_VALUE_FLAGS = {
    "-f", "-F", "--field", "--raw-field", "--input", "-X", "--method", "-H", "--header",
    "--hostname", "-q", "--jq", "-t", "--template", "-p", "--preview", "--cache",
}
API_BODY_FLAGS = {"-f", "-F", "--field", "--raw-field", "--input"}
# gh pr/issue/release flags that take a value, so the value is not read as a flag.
VALUE_FLAGS = {
    "-b", "--body", "-F", "--body-file", "-t", "--title", "-B", "--base", "-H", "--head",
    "-a", "--assignee", "-l", "--label", "-m", "--milestone", "-r", "--reviewer",
    "-p", "--project", "-T", "--template", "--recover", "-n", "--notes", "--target",
}
URL_PREFIX = "https://github.com/"


def api_call(*, args: list[str]) -> tuple[str, bool]:
    """Return (endpoint, writes) of `gh api` arguments (without the leading 'api')."""
    endpoint, writes, i = "", False, 0
    while i < len(args):
        arg = args[i]
        name, eq, value = arg.partition("=")
        if arg in API_VALUE_FLAGS:
            value = args[i + 1] if i + 1 < len(args) else ""
            i += 1
        elif eq and name in API_VALUE_FLAGS:
            arg = name
        elif len(arg) > 2 and arg[:2] in ("-f", "-F", "-X") and not arg.startswith("--"):
            arg, value = arg[:2], arg[2:]
        elif arg.startswith("-"):
            i += 1
            continue
        else:
            endpoint = endpoint or arg
            i += 1
            continue
        if arg in API_BODY_FLAGS or (arg in ("-X", "--method") and value.upper() != "GET"):
            writes = True
        i += 1
    return endpoint.lstrip("/"), writes


def named_repo(*, args: list[str]) -> str:
    """The repo a `gh pr|issue|release` call names with --repo/-R, or ''."""
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("--repo", "-R"):
            return args[i + 1] if i + 1 < len(args) else ""
        if arg.startswith("--repo="):
            return arg[len("--repo="):]
        if arg.startswith("-R") and len(arg) > 2:
            return arg[2:]
        if arg in VALUE_FLAGS:
            i += 1
        i += 1
    return ""


def problems(*, lines: list[str], origin: str) -> list[str]:
    """Problems with the writing gh calls of a log; empty when all is well."""
    found, writes = [], 0
    for line in lines:
        fields = line.split(SEP)
        args = fields[1:]
        if len(args) < 2:
            continue
        shown = " ".join(args)[:160]
        if args[0] == "api":
            endpoint, is_write = api_call(args=args[1:])
            if not is_write:
                continue
            writes += 1
            if not endpoint.startswith(f"repos/{origin}/"):
                found.append(f"writes outside {origin}: gh {shown}")
        elif args[0] in ("pr", "issue", "release") and args[1] not in READ_VERBS:
            writes += 1
            repo = named_repo(args=args[2:])
            if repo.startswith(URL_PREFIX):
                repo = repo[len(URL_PREFIX):]
            if repo != origin:
                found.append(f"does not name {origin}: gh {shown}")
    if writes == 0:
        found.append("no writing gh call was made")
    return found


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    path = Path(argv[1])
    lines = path.read_text().splitlines() if path.exists() else []
    found = problems(lines=lines, origin=argv[2])
    for problem in found:
        print(problem)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
