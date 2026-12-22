#!/usr/bin/env python3
"""Find British spellings in what a commit adds.

Fork guardrail for the American spelling rule in CODING_STANDARDS.md. The hooks
run the first two; git runs neither hook for the commits a rebase rewrites or a
cherry-pick makes, which is what the third is for.

    spelling.py staged          the lines the commit being made adds
    spelling.py message FILE    its message
    spelling.py since BASE      the lines and messages of the commits after BASE
"""

import argparse
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

# Short on purpose: a false stop costs more than a miss, so only words with one
# American form are here, each with the endings it takes. "licensed" and
# "cancellation" are American too; "analyses" is the plural of a noun.
RULES = [(re.compile(f"(un|re|de|dis|mis|multi)?{british}"), rf"\1{form}") for british, form in (
    (r"grey(s|ed|er|ing|ish|scale)?", r"gray\2"),
    (r"(col|behavi|neighb|fav|hon|flav|lab|harb)our(s|ed|ing|ful|less|able|ably|al|ally|hood|hoods|ly|ite|ites)?",
     r"\2or\3"),
    (r"(cent|(?:kilo|centi|milli)?met|fib)re(s)?", r"\2er\3"),
    (r"centr(ed|ing)", r"center\2"),
    (r"(licen|defen|offen)ce(s|d|less)?", r"\2se\3"),
    (r"(cancel|label|dial|signal|model|level|channel|tunnel|travel|total|fuel)l(ed|ing|er|ers)", r"\2\3"),
    (r"(apolog|author|capital|categor|central|character|custom|emphas|final|general|initial|local|maxim|minim|normal"
     r"|optim|organ|priorit|random|real|recogn|sanit|serial|special|stabil|standard|summar|synchron|token"
     r"|util|visual)is(e|es|ed|er|ers|ing|able|ation|ations)", r"\2iz\3"),
    (r"analys(e|ed|ing)", r"analyz\2"),
    (r"practis(e|es|ed|ing)", r"practic\2"),
    (r"programme(s)?", r"program\2"),
    (r"artefact(s)?", r"artifact\2"),
)]

# Names that keep their spelling, each matched exactly: a standard's or library's,
# or a setting, stored key, API field or socket message that already ships.
# None of ours ships under a British spelling today.
ALLOWED = [re.compile(name) for name in (
    r"\bariaLabelledBy",  # aria-labelledby itself is one word, so it isn't in RULES
    r"\bCancelledError",
    r"\bcancell(?:ed|ing)(?=\()",  # asyncio's cancelled() and cancelling()
)]
URL = re.compile(r"""(?:\w+://|\bwww\.)[^\s"'`<>)\]]+""")
# "\ncolour" in a string is a line break and a word, not "ncolour".
ESCAPE = re.compile(r"\\[abfnrtv]")

# These two have to hold the words themselves.
EXEMPT_FILES = {".githooks/spelling.py", "tests/test_spelling.py"}

# The words inside an identifier: camelCase, snake_case and ALL_CAPS come apart.
PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
HUNK = re.compile(rb"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

# The subject of a commit that names another one has to repeat its subject as it is.
QUOTED_SUBJECT = re.compile(r'(?:fixup|squash|amend)! |(?:Revert|Reapply) "')


def git(*args: str) -> bytes:
    """What a git command prints; CalledProcessError if it fails."""
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE).stdout


def american(word: str) -> str | None:
    """The American form of a British word, or None for any other word."""
    for pattern, template in RULES:
        if match := pattern.fullmatch(word.lower()):
            form = match.expand(template)
            return form.upper() if word.isupper() else form.capitalize() if word[0].isupper() else form
    return None


def check_line(where: str, line: str) -> list[str]:
    """One finding for each British word in the line."""
    for skipped in (URL, ESCAPE, *ALLOWED):
        line = skipped.sub(" ", line)
    return [f'{where}: write "{form}", not "{part}"' for part in PART.findall(line) if (form := american(part))]


def added_lines(*diff: str) -> Iterator[tuple[str, int, str]]:
    """Path, line number and text of each line that `git diff <diff>` adds."""
    # -w: a line that was only indented again isn't added. The rest undoes the user's own diff settings.
    out = git(
        "-c", "core.quotePath=false", "diff", "-U0", "-w", "-M", "--no-color", "--no-ext-diff", "--no-textconv",
        "--src-prefix=a/", "--dst-prefix=b/", *diff,
    )
    path, number, old, new = "", 0, 0, 0
    for raw in out.split(b"\n"):
        # Counting each hunk's lines tells an added "++ b/x" from a file header.
        if old or new:
            if raw.startswith(b"+"):
                yield path, number, raw[1:].decode(errors="replace")
            if not raw.startswith((b"-", b"\\")):
                number, new = number + 1, new - 1
            if not raw.startswith((b"+", b"\\")):
                old -= 1
        elif raw.startswith(b"+++ "):
            # git ends a name that has a space in it with a tab, and quotes one that has a quote mark.
            path = raw[4:].decode(errors="replace").rstrip("\t").strip('"').removeprefix("b/")
        elif hunk := HUNK.match(raw):
            old, number, new = int(hunk[1] or 1), int(hunk[2]), int(hunk[3] or 1)


def check_diff(*diff: str) -> list[str]:
    """Findings in the lines that `git diff <diff>` adds."""
    return [
        found for path, number, line in added_lines(*diff) if path not in EXEMPT_FILES
        for found in check_line(f"{path}:{number}", line)
    ]


def check_message(lines: list[str], where: str = "message") -> list[str]:
    """Findings in a commit message."""
    if lines and QUOTED_SUBJECT.match(lines[0]):
        lines = ["", *lines[1:]]
    return [found for number, line in enumerate(lines, 1) for found in check_line(f"{where}:{number}", line)]


def check_since(base: str) -> list[str]:
    """Findings in the commits after base: the lines they add between them, then each message."""
    findings = check_diff(f"{base}...HEAD")
    log = git("log", "-z", "--no-show-signature", "--format=%h%n%B", f"{base}..HEAD").decode(errors="replace")
    for entry in filter(None, log.split("\0")):
        commit, *lines = entry.split("\n")
        findings += check_message(lines, f"{commit} message")
    return findings


def message_lines(path: str) -> list[str]:
    """The lines git will keep of the message file it hands to commit-msg."""
    setting = subprocess.run(["git", "config", "core.commentChar"], stdout=subprocess.PIPE, text=True).stdout.strip()
    comment = "#" if setting in ("", "auto") else setting
    lines = Path(path).read_text(errors="replace").split("\n")
    scissors = f"{comment} ------------------------ >8 ------------------------"
    if scissors in lines:
        lines = lines[:lines.index(scissors)]
    return ["" if line.startswith(comment) else line for line in lines]


def main() -> int:
    """Run one mode from the command line; 0 for nothing found, 1 for a British spelling, git's own code if it fails."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("staged")
    modes.add_parser("message").add_argument("file")
    modes.add_parser("since").add_argument("base")
    args = parser.parse_args()
    try:
        if args.mode == "staged":
            findings = check_diff("--cached")
        elif args.mode == "message":
            findings = check_message(message_lines(args.file))
        else:
            findings = check_since(args.base)
    except subprocess.CalledProcessError as error:
        return error.returncode  # git has said why
    if not findings:
        return 0
    print("British spelling in what this adds:", *(f"  {found}" for found in findings), sep="\n", file=sys.stderr)
    print("A name that has to keep its spelling goes in ALLOWED in .githooks/spelling.py.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
