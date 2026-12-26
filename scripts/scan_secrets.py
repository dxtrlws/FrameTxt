#!/usr/bin/env python3
"""Looks for keys, tokens, personal addresses and private files in what git would publish. Prints them masked.

    scripts/scan_secrets.py            what isn't pushed yet: commits, uncommitted changes, new files
    scripts/scan_secrets.py HEAD       every commit up to here (GitHub's check); takes what `git log` takes

Exits 1 when it finds something, 2 when it couldn't look. .githooks/pre-push runs it on every push. Only patterns that
are hardly ever wrong are here; the pii-secret-audit skill covers what needs judgement (private IPs, names, pictures,
and the name and address commits are made under).
A made-up value that matches goes in secrets-allowed.txt.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

ALLOWED = Path(__file__).with_name("secrets-allowed.txt")

# (what it is, pattern, how many characters are safe to show)
RULES = [
    ("private key", r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY(?: BLOCK)?-----", 0),
    ("AWS key", r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b", 4),
    ("GitHub token", r"\bgh[pousr]_[A-Za-z0-9]{36,}|\bgithub_pat_\w{40,}", 4),
    ("AI key", r"\bsk-[\w-]{20,}", 3),
    ("Stripe key", r"\b[rs]k_live_\w{16,}", 8),
    ("GitLab token", r"\bglpat-[\w-]{20,}", 6),
    ("Google key", r"\bAIza[\w-]{35}", 4),
    ("Plex token", r"X-Plex-Token[\"']?\s*(?:[=:]|%3D)\s*[\"']?[\w-]{20}\b", 0),
    ("Slack token", r"\bxox[abeoprs]-[\w-]{10,}|hooks\.slack\.com/services/[\w/]+", 4),
    ("Discord webhook", r"discord(?:app)?\.com/api/webhooks/\d+/[\w-]{20,}", 7),
    ("npm or PyPI token", r"\bnpm_[A-Za-z0-9]{36}|\bpypi-[\w-]{50,}", 4),
    ("signed token", r"\beyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]+", 3),
    ("password in an address", r"\b[A-Za-z][A-Za-z0-9+.-]{0,20}://[^\s:/@\"'{]{0,100}:[^\s/@\"'${<]{1,200}@", 0),
    ("email address", r"\b[\w.+-]{1,64}@(?!(?:[\w-]{1,63}\.){0,8}(?:example\.(?:com|org|net)|users\.noreply\.github\.com)\b)"
                      r"(?:[\w-]{1,63}\.){1,8}(?!(?:test|example|invalid|localhost|png|jpg|svg)\b)[A-Za-z]{2,}\b", 1),
    # Lower case: Jellyfin's own API has /Users/AuthenticateByName
    ("home folder", r"/(?:Users|home)/(?!(?:runner|node|ubuntu|app|user|username|yourname|you)\b)[a-z][\w.-]*|\b[A-Z]:\\{1,2}Users\\{1,2}(?!(?:Public|you)\b)\w[\w.-]*", 7),
]
RULES = [(what, re.compile(pattern), shown) for what, pattern, shown in RULES]
PRIVATE_FILE = re.compile(r"(?:^|/)(?:\.env(?!\.example$)(?:\..+)?|secret\.key|\.netrc|\.npmrc|\.pypirc|id_(?:rsa|ecdsa|ed25519))$"
                          r"|\.(?:pem|p12|pfx|keystore|har|(?:sqlite3?|db)(?:-wal|-shm|-journal)?)$")


# Everything is searched as text, whatever git or the user's own settings would leave out.
GIT = ["git", "-c", "core.quotePath=false", "-c", "log.showRoot=true"]
WHOLE = ["--no-renames", "--no-relative", "--no-color", "--no-ext-diff"]
LINES = ["-p", "-U0", "--text", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/", *WHOLE]
NAMES = ["--name-only", "-z", "--diff-filter=d", *WHOLE]
LOG = ["log", "--diff-merges=separate"]


def git(*args):
    # A commit swapped with `git replace` is still pushed as it was
    done = subprocess.run([*GIT, *args], capture_output=True, env={**os.environ, "GIT_NO_REPLACE_OBJECTS": "1"})
    if done.returncode:
        raise RuntimeError(f"git {args[0]}: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout.decode(errors="replace")


def lines_of(diff):
    """(commit, file, line number, text) for every added line and commit message line of a `git log` or `git diff`."""
    commit, file, number, in_hunk = "uncommitted", "", 0, False
    for line in diff.replace("\0", "").split("\n"):  # without NULs, UTF-16 reads like any other text
        if re.match(r"commit [0-9a-f]{40}", line):
            commit, file, number, in_hunk = line[7:16], "the commit message", 0, False
        elif line.startswith("diff --"):
            in_hunk = False
        elif line.startswith("@@ "):
            number, in_hunk = int(re.search(r"\+(\d+)", line).group(1)), True
        elif in_hunk:
            if line.startswith("+"):
                yield commit, file, number, line[1:]
                number += 1
        elif line.startswith("+++ "):
            file = line[4:].strip('"\t')[2:]
        elif line.startswith("    "):
            yield commit, file, 0, line[4:]


def names_of(listing):
    """(commit, file) for every file added or changed, from NAMES."""
    commit = "uncommitted"
    for name in listing.split("\0"):
        name = name.lstrip("\n")
        if re.fullmatch(r"commit [0-9a-f]{40}", name):
            commit = name[7:16]
        elif name:
            yield commit, name


def new_files():
    top = git("rev-parse", "--show-toplevel").rstrip("\n")
    names = git("ls-files", "-z", "--others", "--exclude-standard", "--full-name", ":/").split("\0")
    return [(name, Path(top, name)) for name in names if name and Path(top, name).is_file()]


def tag_messages(revision):
    """The message of a tag, which `git log` leaves out. Raises for what isn't a commit in the end."""
    while git("cat-file", "-t", revision).strip() == "tag":
        head, _, message = git("cat-file", "-p", revision).partition("\n\n")
        for text in message.split("\n"):
            yield revision[:9], "the tag's message", 0, text
        revision = head.split("\n", 1)[0].split()[1]
    git("rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}")


def to_check(revisions):
    """The names and the lines to go through."""
    if revisions:
        names = names_of(git(*LOG, *NAMES, "--format=commit %H", *revisions, "--"))
        tags = [line for revision in revisions if re.fullmatch(r"[0-9a-f]{40}", revision) for line in tag_messages(revision)]
        return list(names), [*tags, *lines_of(git(*LOG, *LINES, "--format=medium", *revisions, "--"))]
    names, lines = to_check(["HEAD", "--not", "--remotes"])
    for changes in (["HEAD"], ["--cached"]):  # what's staged can differ from what's in the folder
        names += names_of(git("diff", *NAMES, *changes, "--"))
        lines += lines_of(git("diff", *LINES, *changes, "--"))
    for name, path in new_files():
        names.append(("uncommitted", name))
        text = path.read_bytes().decode(errors="replace").replace("\0", "")
        lines += [("uncommitted", name, number, line) for number, line in enumerate(text.split("\n"), 1)]
    return names, lines


def problems_in(names, lines, allowed):
    for commit, file in names:
        if PRIVATE_FILE.search(file):
            yield f"{commit}  {file}  private file"
    for commit, file, number, text in lines:
        for what, pattern, shown in RULES:
            for match in pattern.finditer(text):
                if match.group() not in allowed:
                    where = f"{file}:{number}" if number else file
                    yield f"{commit}  {where}  {what}  {match.group()[:shown]}*** ({len(match.group())} characters)"


def main(revisions):
    try:
        allowed = {line for line in ALLOWED.read_text().splitlines() if line and not line.startswith("#")}
        names, lines = to_check(revisions)
    except (RuntimeError, OSError) as exc:
        print(f"Couldn't look for secrets: {exc}", file=sys.stderr)
        return 2
    problems = list(dict.fromkeys(problems_in(names, lines, allowed)))  # a merge shows a line once per parent
    for problem in problems:
        print(problem)
    if problems:
        print(f"\n{len(problems)} found. Take each out of its commit too, not only the newest one. If it's made up, "
              "add it to scripts/secrets-allowed.txt.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
