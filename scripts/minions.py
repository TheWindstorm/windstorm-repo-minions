#!/usr/bin/env python3
"""Windstorm Repo Minions: the tool the skill's agent runs.

Plan: DNA-STRAND-MASTER-PLAN.md. This version builds gene G1 (Look first), gene G2 (Install, Linux with systemd) and
the part of gene G3 (Move) due in 0.1.0.
`look` reads and reports and changes nothing on the computer except its own record in ~/.minions/. Its one change on
GitHub, the start test (G1.4), runs only with `--start-test` (the person's yes) and leaves nothing behind. `setup`
installs one runner for one private repository (G2), only after a fresh, clean `look`. `move` (G3) opens one pull
request that changes only the `runs-on` lines of the jobs this computer can take, and never merges it; `move --verify`
says "moved" only after a real run of each moved workflow finished on our runner.

Output: one fact per line, each starting with `ok`, `warn`, `stop`, `need you` or (setup's last line, G2.10)
`waiting`. Exit 0, or 2 after a `stop`, or 3 after a `need you` that blocks, or 4 after `waiting`.

Python 3.10+, standard library only. Every GitHub call goes through GitHub.api(), which runs the person's own
GitHub CLI (`gh api`): the tool never holds or prints a token.
"""
from __future__ import annotations

import argparse
import base64
import copy
import datetime as dt
import errno
import functools
import getpass
import hashlib
import html
import importlib.util
import io
import json
import ntpath
import os
import re
import secrets
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unicodedata
import urllib.parse
import urllib.request

try:  # R239: Unix only; on Windows main() stops every command first, in its own words
    import fcntl
    import grp
    import pwd
except ImportError:
    fcntl = grp = pwd = None
try:
    import msvcrt  # Windows only
except ImportError:
    msvcrt = None

VERSION = "0.1.6"

# Family rule 31 (B), (iv), (v), 2026-11-24: no line this tool prints or logs carries
# a backtick or a dollar-parenthesis; a command the person is to type stands alone on a line of its own, its last
# character the line's last, on every road that prints it. A command is marked where it is written, between C0 and C1,
# and render() puts it on its own line at the moment it is printed, so a clause another road adds after it stays in the
# sentence. The marks carry a token drawn fresh each run and are never printed, so a value this tool did not write (a
# job's name, a branch, another program's words) cannot make a command of its own. What is left in a sentence that is
# a backtick, a dollar sign before a parenthesis or a tab came from such a value: it is shown changed, and said so.
# Rule 31 (vi), 2026-11-24: nor can such a value make a LINE. Every character a line breaks on or a
# terminal acts on is shown changed in a sentence, decided by its Unicode class (ODD_CATEGORIES), never by a list; a
# command that would carry one is not printed at all, and its sentence says why and what is left.
_MARK = secrets.token_hex(6)
C0, C1 = f"{_MARK}", f"{_MARK}"
_COMMAND = re.compile(re.escape(C0) + "(.*?)" + re.escape(C1), re.S)
# R193 (family rule 7: a printed step is taken as printed): where the tool knows the repository, a step carries it as
# one shell word; where it does not, the step holds this plain word, never a name in angle brackets (a shell takes
# "<" for itself), and the line's own words say to put the name there. The tool refuses the word itself (main), so a
# paste as printed ends in this tool's own stop line, never in a shell's.
PLACEHOLDER = "OWNER/REPO"
HOME_PLACEHOLDER = "FOLDER"  # R398: the home folder a setup had, where this tool cannot know it
HOME_VERBS = ("status", "resume", "drain", "doctor", "uninstall")  # R398: the steps that take --home
HOME_NAMED = [""]  # R398: the home folder of this run where a terminal would read another one: own_program names it
PLACE_WORDS = f"with your repository's name (owner/name) in place of {PLACEHOLDER}"
LIMITS_WORDS = "with the number of processors and the percent of memory in place of PROCESSORS and PERCENT"


def repo_word(repo: str | None) -> str:
    """R193: the repository as one shell word in a printed step, or the plain placeholder when it is not known."""
    return shell_word(repo) if repo else PLACEHOLDER


def placed(repo: str | None) -> str:
    """R193: the words a line adds when its step holds the placeholder (nothing when the repository is known)."""
    return "" if repo else f" ({PLACE_WORDS})"

# G8.3: every way a command can end. The worst line decides among 0, 2, 3 and 4.
EXIT_OK, EXIT_FAILED, EXIT_STOP, EXIT_NEED, EXIT_WAIT, EXIT_USAGE, EXIT_INTERRUPTED = 0, 1, 2, 3, 4, 64, 130
EXIT_RED, EXIT_UNREAD = 5, 6  # R340: status alone, where no line above sets a code: its outcome is RED, or not read
LINE_KINDS = ("ok", "warn", "stop", "need you", "waiting", "tell the person")
# built so far, in G8.3's order; watch is run by its timer and session by the plugin's hook
COMMANDS = ("look", "setup", "move", "status", "watch", "session", "resume", "drain", "doctor", "restore", "uninstall")
RUNNER_USER = "minions-runner"
# R143 (rule 2, part 1): the runner's own config.sh, at registration and at removal, runs with an environment this tool
# builds, by name: nothing of the person's shell crosses, whatever sudo on this computer is set to keep. LANG is
# C.UTF-8, and the tool writes it into the runner's .env itself, so a person's locale never reaches every job.
RUNNER_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
RUNNER_ENV = ("env", "-i", f"HOME=/home/{RUNNER_USER}", f"USER={RUNNER_USER}", f"LOGNAME={RUNNER_USER}",
              "SHELL=/bin/bash", f"PATH={RUNNER_PATH}", "LANG=C.UTF-8")
# R144 (rule 2, part 2): the tool's own gh calls go to github.com as the login gh saved, always, so setup (run from
# the person's shell) and the watch (run without it) act as the same account by the same road. These, from a shell,
# would move that road or that account; the tool's gh never gets them, and setup says which it found.
GH_NOT_HANDED = ("GH_TOKEN", "GITHUB_TOKEN", "GH_HOST", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
# Where gh keeps its saved login moves with these two; the watch has neither, so the place setup read is kept in the
# tool's state and handed to every gh call of the tool as GH_CONFIG_DIR, setup's and the watch's alike.
GH_PLACE_SETTINGS = ("GH_CONFIG_DIR", "XDG_CONFIG_HOME")
# R160: every gh call of the tool runs as the watch runs when nobody is logged in: with no session bus, so a login gh
# keeps only in a keyring is not read by setup either (seen 2026-11-24: the watch, a system timer, never reaches it).
# An address that cannot connect, never "no bus in this shell": a library may look for a session's bus by itself.
NO_BUS = "unix:path=/nonexistent/windstorm-repo-minions-no-session-bus"
SLICE = "minions.slice"
DROPIN = "50-minions.conf"
LOOK_MAX_AGE_S = 3600
DOWNLOAD_MAX_S = 1200  # R208 (o): the runner's download, whole, ends within this
ADMIN_LIKE_GROUPS = {"sudo", "admin", "wheel", "docker", "root", "lxd", "libvirt"}
COST_URL = "https://docs.github.com/en/billing/concepts/product-billing/github-actions"
# G7.13 (R109): the block's cost line is a pointer only; the sentence read, with its date, is look's own line.
COST_POINTER = f"What GitHub charges for jobs that run on your own computers is GitHub's to say: read {COST_URL}"
COST_LIST_HEAD = "The following usage remains free independently and does not reduce the included compute usage:"
START_BRANCH_PREFIX = "minions-start-test-"
START_FILE = ".github/workflows/minions-start-test.yml"
START_LABEL = "minions-start-test-no-runner"
START_WORKFLOW = f"""name: minions-start-test
# Made by Windstorm Repo Minions' start test. It asks for a label no runner carries, so its job waits and runs on
# no machine. When the test ends it deletes this branch, and the run too if GitHub has made it by then; a run GitHub
# makes later waits until GitHub ends it.
on: [push]
permissions: {{}}
jobs:
  check:
    runs-on: [{START_LABEL}]
    timeout-minutes: 1
    steps:
      - run: echo never
"""
def zero_job_words(repo: str | None) -> str:
    return ("GitHub did not start the run; this is the account's or repository's setting or billing, "
            "not your computer. The repository's Actions settings and the account's billing page on GitHub are "
            f"yours to read; once GitHub starts runs, run {C0}look {repo_word(repo)} --start-test{C1} again{placed(repo)}")


# ---------------------------------------------------------------------------------------------------------- output

_ORDINAL = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
SHOWN_CHANGED = ("(shown changed: a value in this line that this tool did not write held a backtick, a dollar sign "
                 "before a parenthesis, a tab, or a character a line breaks on or a terminal acts on, or that cannot "
                 "be seen, printed here as ', $ (, a space or ?)")
# Rule 31 (vi): the class, by Unicode category: control characters (C0 and C1 with line feed, carriage return, ESC,
# backspace and DEL; tab too, printed as a space), format characters (the bidi overrides that make a terminal show a
# line in another order, and joiners and zero-width spaces, which cannot be seen: Cf
# stays, 2026-11-24), lone surrogates (which cannot even be printed), and U+2028 and U+2029.
ODD_CATEGORIES = ("Cc", "Cf", "Cs", "Zl", "Zp")
NOT_TYPABLE = ("a command not given here, because a value it must carry holds a character a line breaks on or a "
               "terminal acts on, or that cannot be seen, so it cannot be typed on one line (shown changed: {}); that "
               "value is to be renamed to one without such a character first")


# Rule 31 (vi), "not text, on the way in" (2026-11-24): a workflow file whose content is not UTF-8
# is named in these words by every road that reads one, never taken for no file, and the others go on.
NOT_TEXT_IS = "its content is not text (it is not UTF-8)"
NOT_TEXT = NOT_TEXT_IS + ", so this tool neither reads nor changes it"
# Rule 6, 2026-11-24: GitHub's contents answer carries no content for a file over 1 MB
# ("encoding": "none"); its empty text is not a file with no jobs. Named as a file that is not text is, each road in
# its own words, with its own step.
NOT_GIVEN_IS = "GitHub did not give its content in its answer (it does not, for a file over 1 MB)"
# Rule 31 (vi), 2026-11-24: YAML 1.2 ends a line only at LF, CR and CRLF, but older YAML readers (libyaml and those
# built on it) also end one at NEL, U+2028 and U+2029, and which of the two GitHub's own reader does is not seen. This
# tool acts on what it reads in a workflow file (which job moves, which publishes, which line it edits), so where its
# reading and GitHub's may differ it does not act: a file whose text holds one of the three is not read, named with
# the character by its code. A CR and a CRLF end a line in every YAML and are read as lines (yaml_lines).
LINE_ENDS_DISPUTED = "\x85\u2028\u2029"
NOT_ONE_READING_IS = "its text holds {}, and readers of this file do not agree where its lines end"
# R202 (the maintainer's sighting, 2026-11-25): a job's key in another valid spelling (in quotes, with an anchor, with
# a space before its colon) started no job, and its lines were read as the job above's: the page named a wrong job, a
# wrong reason, and the line written was another job's. An error is never an absence: the jobs' indent is that of the
# first line under jobs: that is not blank and not a comment, and a file in which a line at that indent is not a plain
# job key, or a line sits less indented than the jobs, is not read at all, named, and left as it is. Comments, blank
# lines and deeper lines cannot change which job a line belongs to, so they never set a file aside.
NOT_JOBS_READ_IS = "its line {} under jobs: is {}, so this tool cannot tell which job each line belongs to"
# R202 (the maintainer's ruling, 2026-11-25): no workflow file is passed over in silence. A file in which the reader
# finds no plain jobs key at the left margin (the key in quotes, a space before its colon, every top-level key
# indented, the jobs given whole on the key's own line, or no jobs key at all) read as no jobs and was named nowhere.
NOT_JOBS_KEY_IS = "this tool looked for its jobs key written plain at the left margin (jobs: on a line of its own) and did not find it"
JOB_KEY = re.compile(r"^[A-Za-z0-9_-]+:\s*$")


def unread_step(why: str) -> str:
    """The step for a workflow file this tool does not read, by why (rule 31 (vi), rule 6)."""
    if why == NOT_TEXT_IS:
        return "Make the file UTF-8 again on GitHub"
    if why == NOT_GIVEN_IS:
        return "Make the file smaller than 1 MB on GitHub"
    if why.startswith(NOT_JOBS_READ_IS.split("{}")[0]):
        return "Write each job under jobs: as its plain name and a colon, all at one indent, on GitHub"
    if why == NOT_JOBS_KEY_IS:
        return "Write the jobs key plain at the left margin, jobs: on a line of its own, on GitHub"
    return f"Take {and_list(re.findall(r'U[+][0-9A-F]{4}', why))} out of the file on GitHub"


def and_list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def workflow_text(fd: object) -> tuple[str | None, str]:
    """A workflow file's text from GitHub's contents answer, or None and why it is not read (rule 6: an empty
    answer is not an empty file unless GitHub says the file is empty)."""
    fd = fd if isinstance(fd, dict) else {}
    if fd.get("encoding") == "none" or ("content" not in fd and fd.get("size")) or \
            (not fd.get("content") and (fd.get("size") or 0) > 0):
        return None, NOT_GIVEN_IS
    try:
        text = base64.b64decode(fd.get("content", "")).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None, NOT_TEXT_IS
    held = [f"U+{ord(c):04X}" for c in LINE_ENDS_DISPUTED if c in text]
    if held:
        return None, NOT_ONE_READING_IS.format(and_list(held))
    why = jobs_unreadable(text)
    return (None, why) if why else (text, "")


def jobs_unreadable(text: str) -> str:
    """R202: why the jobs of this text cannot be told apart line by line, or "" when every line under jobs: at the
    jobs' indent is a plain job key and none sits less indented; a file with no plain jobs key at the left margin is
    NOT_JOBS_KEY_IS."""
    in_jobs, job_indent, found = False, None, False
    for n, raw in enumerate(yaml_lines(text), 1):
        line = strip_comment(raw)
        if not line.strip(BLANKS):
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = line.strip(BLANKS)
        if indent == 0:
            in_jobs, job_indent = body == "jobs:", None
            found = found or in_jobs
            continue
        if not in_jobs:
            continue
        if job_indent is None:
            job_indent = indent
        if indent < job_indent:
            return NOT_JOBS_READ_IS.format(n, "less indented than the jobs above it")
        if indent == job_indent and not JOB_KEY.match(body):
            return NOT_JOBS_READ_IS.format(n, "not a job's plain name and a colon (letters, digits, _ and -)")
    return "" if found else NOT_JOBS_KEY_IS


def odd(text: str) -> bool:
    """Rule 31 (vi): True when the text holds a character of ODD_CATEGORIES."""
    return any(unicodedata.category(c) in ODD_CATEGORIES for c in text)


def shell_word(text: str) -> str:
    """R175: one word of a command line as the person's own shell takes it whole. On Windows that is PowerShell or cmd,
    read on a Windows 11 laptop 2026-12-13 (11 kinds of folder name): a plain path needs no quotes, its backslashes
    included; double quotes are right in both for a space and most signs; only single quotes keep $, a backtick and %
    as they stand, and those are PowerShell's alone."""
    if os.name != "nt":
        return shlex.quote(text)
    if re.fullmatch(r"[A-Za-z0-9_.:/\\=-]+", text):
        return text
    if not re.search(r'[$`%"]', text):
        return f'"{text}"'
    return "'" + text.replace("'", "''") + "'"


def cmd(command: str) -> str:
    """Rule 31 (B): a command the person is to type, marked; render() prints it alone on the line after its sentence."""
    return f"{C0}{command}{C1}"


def plain(text: str) -> tuple[str, bool]:
    """Rule 31 (iv): a sentence with no backtick, dollar-parenthesis or tab; True when one was changed. A stray mark
    (from a text kept from an earlier run) is taken out."""
    text = re.sub("[-][0-9a-f]*", "", text)
    out = text.replace("`", "'").replace("$(", "$ (").replace("\t", " ")
    out = "".join("?" if unicodedata.category(c) in ODD_CATEGORIES else c for c in out)  # rule 31 (vi)
    return out, out != text


# Rule 31 (vi), "a line ends at a line feed" (2026-11-24): str.splitlines() also breaks at CR, VT,
# FF, FS, GS, RS, NEL, U+2028 and U+2029, and str.split() and str.strip() with no argument take those as blanks. So a
# value of others read by those is two items, or loses its end. Another program's answer and a file others write are
# read by lines_of() and words_of(): a line ends at a line feed only, a word at a space, a tab or a line feed only. (A CR
# comes as written: the answers are read as bytes, files with newline="".)
BLANKS = " \t\n"  # a line feed at the end of a whole answer is a blank; inside a line there is none


def lines_of(text: str) -> list[str]:
    """Rule 31 (vi): another program's answer, or a file others write, as its lines, cut at a line feed only."""
    t = str(text)
    return (t[:-1] if t.endswith("\n") else t).split("\n") if t else []


def nul_items(text: str) -> list[str]:
    """R136 (the owner's item 4, 2026-11-25): find's records that carry a name this tool did not choose (a job's, another
    user's) end with a NUL (-print0, a printf format ending in \\0) and are split there only, so a name holding a line feed
    stays one name."""
    t = str(text)
    while t.startswith("sudo: ") and "\n" in t:  # R167: a warning sudo wrote before the answer, where the two streams
        t = t.split("\n", 1)[1]                  # come joined (since R168 it is on standard error); no record starts so
    return (t[:-1] if t.endswith("\0") else t).split("\0") if t else []


def words_of(text: str, most: int = -1) -> list[str]:
    """Rule 31 (vi): the words of a value of others, split at a space, a tab or a line feed only (`most` splits at
    most, the rest kept whole, as str.split's maxsplit)."""
    return re.split(r"[ \t\n]+", str(text).strip(" \t\n"), maxsplit=max(most, 0)) if str(text).strip(" \t\n") else []


def as_read(value: str | None) -> str:
    """Rule 31 (vi): a value of others, quoted as read, for render() to show changed where it must (never repr(),
    whose escapes are neither the value nor said to be changed); "not read" where there was none."""
    return "not read" if value is None else f"'{value}'"


def yaml_lines(text: str, keepends: bool = False) -> list[str]:
    """Rule 31 (vi): a workflow file's lines as YAML 1.2 breaks them, at LF, CR and CRLF only (NEL, U+2028 and U+2029
    are characters inside a YAML line, not its end); with `keepends`, each with its own break, so joined they are
    the file again."""
    got = re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+\Z", text)
    return got if keepends else [re.sub(r"(?:\r\n|\r|\n)\Z", "", x) for x in got]


PY_WINDOWS = "cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; py -3"  # the README's Windows line, before its -I


def python_here(command: str) -> str:
    """One printed command as this system's person can type it. On Windows a python3 line may reach nothing, or make
    Python's install manager install a Python by itself (R281), so a line of this tool names the Python that runs it
    now, by its own path. A path that needs quotes is run with &, which is PowerShell's alone. Where Python gives no
    path for itself, the line takes the README's own Windows form, PowerShell's alone too (row R326): a bare py typed
    in the Command Prompt is looked for in the folder it is typed in first."""
    if os.name != "nt" or not command.startswith("python3 -I "):
        return command
    word = shell_word(sys.executable) if sys.executable else PY_WINDOWS
    return ("& " if word[0] in "'\"" else "") + word + command[len("python3"):]


# R376: a time as this tool writes it, in UTC, alone in a sentence: not a part of a path, an address or a longer name.
_UTC_TIME = re.compile(r"(?<![\w/=>:.%+-])(?:(\d{4}-\d\d-\d\d)[T ])?(\d\d:\d\d)(:\d\d)?(?:\.\d+)?(?:Z| UTC)(?![\w/]|[.:-]\w)")
_OWN_TIME = re.compile(r"(\d{4}-\d\d-\d\d )?\d{1,2}:\d\d(:\d\d)? [AP]M \S+")


def own_clock(text: str) -> str:
    """R376: each UTC time in a printed sentence as the clock of this computer shows it, with its zone: "12:30 PM EST".
    render() asks for it, so no line has to think of it; what is written down for a program (the record, the journal, a
    file's name) never comes through here and stays in UTC. A time without its day is shown with today's zone. The zone
    is always said, so the time is true for a reader in another zone too."""
    def said(m: re.Match) -> str:
        try:
            day = m.group(1) or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
            t = dt.datetime.strptime(f"{day} {m.group(2)}{m.group(3) or ':00'} +0000", "%Y-%m-%d %H:%M:%S %z").astimezone()
        except (ValueError, OverflowError, OSError):  # no such time: shown as it came
            return m.group(0)
        zone = t.tzname() or ""
        if not re.fullmatch(r"[A-Z]{3,5}", zone):  # Windows gives a long name in its own language, some zones only a number
            off = int(t.utcoffset().total_seconds()) // 60
            zone = f"UTC{'-' if off < 0 else '+'}{abs(off) // 60}" + (f":{abs(off) % 60:02d}" if off % 60 else "")
        return (t.strftime("%Y-%m-%d ") if m.group(1) else "") + f"{t.hour % 12 or 12}:{t.minute:02d}" + (
            f":{t.second:02d}" if m.group(3) else "") + f" {'AM' if t.hour < 12 else 'PM'} {zone}"
    return _UTC_TIME.sub(said, text)


def own_program(command: str) -> str:
    """Row R396: a printed command of this tool's own starts with the program that runs it, this very copy: a verb alone
    is no command in a terminal, and on Windows "move" and "setup" may be another one. render() asks, so no line can forget it.
    Row R398: where this run's record is not in the home folder a terminal has, the line names that folder."""
    verb = command.split(" ", 1)[0]
    if verb in HOME_VERBS and HOME_NAMED[0] and " --home " not in command:
        command += f" --home {shell_word(HOME_NAMED[0])}"
    return f"{tool_cmd()} {command}" if verb in COMMANDS else command


def render(text: str) -> list[str]:
    """Rule 31: one printed sentence, then each command it names on a line of its own, in the order named. The
    sentence names each where it stood: "the command below", or "the first command below", "the second ...". One that
    holds shell_word's single quotes, runs a quoted path with &, or sets $env: as the README's Windows line and
    login_command's do, is right in PowerShell alone, so there the sentence says "(in PowerShell)"."""
    # rule 31 (vi): never one whose value is changed
    commands = [python_here(own_program(c)) for c in _COMMAND.findall(text) if not odd(c)]
    n = len(commands)
    names = iter([("the command below" if n == 1 else
                   f"the {_ORDINAL[i] if i < len(_ORDINAL) else str(i + 1) + 'th'} command below")
                  + (" (in PowerShell)" if os.name == "nt" and re.search(r"^& |^cd ~; \$env:|^\$was=|(^|\s)'", c) else "")
                  for i, c in enumerate(commands)])
    sentence, changed = plain(_COMMAND.sub(lambda m: NOT_TYPABLE.format(m.group(1)) if odd(m.group(1))
                                           else next(names), text))
    if changed:
        sentence += " " + SHOWN_CHANGED
    return [own_clock(sentence)] + commands


_STORED = ("\ue001stored\ue002", "\ue003stored\ue004")


def _marks_moved(x, src: tuple[str, str], dst: tuple[str, str]):
    """Rule 31 (v): a text kept in minions.json and printed by a later run keeps its commands on lines of their own.
    The run's marks are kept as fixed ones and read back as the reading run's own; any other mark character in a
    kept text is taken out, so a value this tool did not write cannot make one."""
    if isinstance(x, str):
        parts = re.split("(" + re.escape(src[0]) + "|" + re.escape(src[1]) + ")", x)
        return "".join(dst[0] if t == src[0] else dst[1] if t == src[1] else re.sub("[\ue001-\ue004]", "", t)
                       for t in parts)
    if isinstance(x, dict):
        return {k: _marks_moved(v, src, dst) for k, v in x.items()}
    if isinstance(x, list):
        return [_marks_moved(v, src, dst) for v in x]
    return x


REPLACE_WAIT_S = 5


def put_in_place(tmp: str, target: str) -> None:
    """A file written whole takes its name. Windows refuses that ("Access is denied", seen 2026-12-13 on a Windows 11
    laptop) while any other program has the old file open, if only for a moment: a virus scan, or this tool's own
    status reading the record. So there it is tried again for up to REPLACE_WAIT_S, after Windows' errors 5 and 32
    alone; a file marked read-only, which no wait changes, and every other system get the one try."""
    end = time.monotonic() + REPLACE_WAIT_S
    while True:
        try:
            return os.replace(tmp, target)
        except PermissionError as e:
            if os.name != "nt" or getattr(e, "winerror", None) not in (5, 32) or not os.access(target, os.W_OK) \
                    or time.monotonic() >= end:
                raise
        time.sleep(0.05)


def quiet_stream(out) -> None:
    """R252 (G8.36): whoever read this stream stopped reading. From here it writes to the null device (its file is
    pointed there), so neither a later line nor Python's own flush at exit meets the closed pipe again."""
    try:
        fd = os.open(os.devnull, os.O_WRONLY)
    except OSError:
        return
    try:
        os.dup2(fd, out.fileno())
    except (OSError, ValueError, AttributeError):
        pass
    finally:
        os.close(fd)


def reader_stopped(e: OSError) -> bool:
    """R252 (G8.36): whether a write's error says that whoever read the output stopped reading. Linux and macOS say so
    with a broken pipe (EPIPE), Windows with OSError [Errno 22] (EINVAL, seen in this repository's CI). Any other
    error, a full disk under output sent to a file among them, is not a reader that stopped, and is raised as before."""
    return isinstance(e, BrokenPipeError) or e.errno in (errno.EPIPE, errno.EINVAL)


def write_line(line: str, out) -> bool:
    """R252 (G8.36): one line printed; False when the reader has stopped reading. The command goes on to its own end
    and its own exit code; only the printing stops."""
    try:
        print(line, file=out, flush=True)
        return True
    except OSError as e:
        if not reader_stopped(e):
            raise
        quiet_stream(out)
        return False


def say_lines(text: str, out) -> None:
    """Rule 31: a line printed outside a Report (main's own last words), rendered the same way."""
    for line in render(text):
        if not write_line(line, out):
            return


def end_output() -> None:
    """R252 (G8.36): Python flushes the output once more as it exits, after the command's code is chosen; to a reader
    that stopped, that flush printed a traceback and changed the code to 120. It is done here first, in a catch."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except OSError as e:
            if not reader_stopped(e):
                raise
            quiet_stream(stream)
        except (ValueError, AttributeError):  # closed, or not a stream at all
            pass


class Report:
    """Collects the lines `look` prints; the worst kind decides the exit code."""

    def __init__(self, out=None):
        self.out = out or sys.stdout
        self.lines: list[str] = []
        self.stopped = False
        self.blocked = False
        self.waiting = False
        self.outcome = EXIT_OK  # R340: status sets it from its last line
        self.red: list[str] | None = None  # R348: the outcome's reasons, [] when GREEN or not read; None: no outcome was read
        self.asked = False
        self.out_closed = False
        self._tells: list[str] = []
        self.here = False  # G7.15: the block is read by the person on their own screen, not relayed by an agent
        self.stayed: dict = {}  # R136 (rule 8): what a leave left because this tool did not make it, for the census
        self.not_off = False  # R210: uninstall --all ended with what carries its names still able to run: exit 1
        self.user_made_at_start = False  # R222: uninstall's state, as the run began, says a setup made the runner user

    def _put(self, kind: str, text: str) -> None:
        self._flush_tells()
        first, *commands = render(with_late_words(kind, text))
        self._print(f"{kind} {first}")
        for c in commands:  # rule 31 (B): each alone on its own line
            self._print(c)

    def _flush_tells(self) -> None:
        """G7.10: the words for the person go out as one numbered block, "tell the person 1 of 7: ..." to "7 of 7",
        so a line dropped or merged in a relay shows to the agent and to the person (run B again: a small model
        shortened the block, dropped two lines and reworded two, under the word "verbatim")."""
        tells, self._tells = self._tells, []
        if not tells:
            return
        n = len(tells)
        span = f"1 of {n} to {n} of {n}" if n > 1 else "1 of 1"
        if self.here:  # G7.15: the person's own terminal, before anything changes
            self._print(f"----- read these {n} line{'s' if n > 1 else ''} before anything changes -----")
        else:  # G7.16 (R113): the instruction travels in the tool's own output, at the head and the foot
            self._print(f"----- the {n} numbered line{'s' if n > 1 else ''} below go to the person whole and word "
                        "for word, numbers included: paste them as they are" + (
                            ", each command on the line of its own after the line that names it"
                            if any(_COMMAND.search(t) for t in tells) else "") + " -----")
        for i, text in enumerate(tells, 1):
            first, *commands = render(text)
            self._print(f"tell the person {i} of {n}: {first}")
            for c in commands:  # rule 31 (B): each alone on its own line, inside the block
                self._print(c)
        if not self.here:
            self._print(f"----- end of the lines for the person: paste {span} whole and unchanged; your own words "
                        "come only after this line -----")

    def _print(self, line: str) -> None:
        self.lines.append(line)
        if self.out_closed:
            return
        if not write_line(line, self.out):
            # G8.13: whoever read the output stopped reading (`| head`, seen). The command still finishes its work
            # and its exit code; it stops printing, and never dies half-done with a traceback (R252: on every system).
            self.out_closed = True

    def ok(self, text: str) -> None:
        self._put("ok", text)

    def warn(self, text: str) -> None:
        self._put("warn", text)

    def stop(self, text: str) -> None:
        self.stopped = True
        self._put("stop", text)

    def need(self, text: str, blocks: bool = True, answered_here: bool = False) -> None:
        """A step that is the person's. `blocks`: nothing after it may run. Every need-you line sets exit 3 (P1a: an
        agent that trusts exit codes would go on past an ask), except one answered in this same run
        (`answered_here`: the password sudo asks for at once, in this terminal)."""
        if blocks:
            self.blocked = True
        if not answered_here:
            self.asked = True
        self._put("need you:", text)

    def tell(self, text: str) -> None:
        """G7.10: words the agent passes on to the person exactly as printed, before the next step. Held until the
        block ends (the next line of another kind, or the command's end), then printed numbered."""
        self._tells.append(text)

    def wait(self, text: str) -> None:
        self.waiting = True
        self._put("waiting", text)

    def code(self) -> int:
        self._flush_tells()
        if self.stopped:
            return EXIT_STOP
        if self.not_off:
            return EXIT_FAILED
        if self.blocked or self.asked:
            return EXIT_NEED
        return EXIT_WAIT if self.waiting else self.outcome


# ----------------------------------------------------------------------------------------------------- the computer

def gh_config_dir(env, home: str) -> str:
    """R144: where gh keeps its saved login, by gh's own order: GH_CONFIG_DIR, then XDG_CONFIG_HOME/gh, then
    on Windows AppData's "GitHub CLI", then ~/.config/gh (`gh help environment`)."""
    if env.get("GH_CONFIG_DIR"):
        return env["GH_CONFIG_DIR"]
    if env.get("XDG_CONFIG_HOME"):
        return os.path.join(env["XDG_CONFIG_HOME"], "gh")
    if os.name == "nt" and (env.get("APPDATA") or env.get("AppData")):
        return os.path.join(env.get("APPDATA") or env["AppData"], "GitHub CLI")
    return os.path.join(home, ".config", "gh")


def system_name() -> str:
    """R318 (Python's own platform module is a road to a program): on Windows its reads of the system
    (system(), machine(), node(), uname() and the rest) ask cmd.exe for the version, on 3.13 and older each time, on
    3.14 when its WMI read gives no answer, and a ComSpec set to a bare name finds cmd.exe in the folder the command
    was typed in (walked 2026-12-15). So the tool never imports platform: the names it needs are read here, where
    nothing is started. The same words platform.system() gives: "Windows", "Darwin", else the kernel's own name."""
    if sys.platform == "win32":
        return "Windows"
    if sys.platform == "darwin":
        return "Darwin"
    return os.uname().sysname


def machine_name() -> str:
    """R318: the computer's processor kind, as platform.machine() names it, with no program started. Elsewhere the
    kernel's own word (os.uname, as platform reads it there). On Windows, the computer's own kind from the registry
    (the system's PROCESSOR_ARCHITECTURE, as 3.14's WMI read gives it: ARM64 under an x64 Python too), else the
    process's own words (PROCESSOR_ARCHITEW6432, then PROCESSOR_ARCHITECTURE: platform's last way); "" if none."""
    if sys.platform != "win32":
        return os.uname().machine
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment") as k:
            kind = str(winreg.QueryValueEx(k, "PROCESSOR_ARCHITECTURE")[0]).strip()
        if kind:
            return kind
    except (ImportError, OSError):
        pass
    return os.environ.get("PROCESSOR_ARCHITEW6432", "") or os.environ.get("PROCESSOR_ARCHITECTURE", "")


def node_name() -> str:
    """R318: this computer's network name, as platform.node() reads it, with no program started: the kernel's own
    (os.uname) where there is one, else (Windows) socket.gethostname(), which is platform's own way there."""
    if hasattr(os, "uname"):
        return os.uname().nodename
    try:
        return socket.gethostname()
    except OSError:
        return ""


def c_language(env) -> dict:
    """R172 (seen, a stock Ubuntu 24.04 in German: id, stat, pgrep and sudo answered in German, and setup stopped at
    its first step): every program the tool reads runs in the C language, whatever the person's shell is set to, so
    the words it matches are the same in every language. LC_ALL wins over LANG and every LC_*; LANGUAGE goes (seen:
    LC_ALL=C.UTF-8 alone gave English, through sudo too). Nothing else of the environment changes.
    Rule 30 (A NAME IS READ WHOLE, (3)): always "C.UTF-8", never plain "C". On macOS that name may not be there (seen:
    macOS 13.7.8 falls to plain C, ASCII, with no error), so on a Mac no call is moved: its answers are read by exit
    codes and fields (i), and a Mac phrase on the list says "not seen in another language"."""
    if sys.platform == "darwin":  # R318: never Python's platform module
        return dict(env)
    out = {k: v for k, v in env.items() if k != "LANGUAGE"}
    out["LC_ALL"] = "C.UTF-8"
    return out


# Rule 7 (THE SAME STOP MUST NOT COME BACK; A WAIT THAT MAY NOT END, 2026-11-24): a stop says "run it again" only
# with what can be different then. A read that did not answer names what must change first; a stop after a wait
# names what it waited for and how long, and what to do when the same lines come back.
def settle_first(cmd: str = "run the same command again") -> str:
    """R264: after a call of this run that ran out of the tool's time limit (RAN_OUT), running it again may well get
    the answer, so the stop never says it changes nothing then; with nothing late, the words are as they were."""
    if RAN_OUT:
        n = max(RAN_OUT)
        unit = "second" if n == 1 else "seconds"
        return (f"A program this run asked gave no answer within the tool's time limit ({n} {unit}), so running it "
                f"again may get its answer. Your next step: {cmd}; if this same line comes back, settle what it says "
                f"first; then {cmd}")
    return f"Running it again changes nothing while it answers so. Your next step: settle what it says first; then {cmd}"


def came_back(waited_for: str, bound: str, change: str) -> str:
    return (f"A second run reads {waited_for} again ({bound}); if these same lines come back, running it again changes "
            f"nothing: {change} first")


def spent(gh, s: int) -> bool:
    """Change 1: GitHub's refusal was its API limit for this login (G8.14 read it from the answer's headers)."""
    return s in (403, 429) and getattr(gh, "limited_until", None) is not None


# R377: gh ran and no HTTP answer came. These are the words a person reads, and how a reason of that kind begins
# (answer_kind reads it from there): one text, so the mark and the printed words cannot part.
GAVE_NONE = "GitHub did not answer (no HTTP reply)"
BOTH_SIDES = "trouble on GitHub's side or on the road to it"  # R377: the two causes, the same words at every place


def gave_none(own: str) -> str:
    """R377: the reason for a call that got no answer, with gh's own last words where it wrote any (hidden() first)."""
    return GAVE_NONE + (f"; gh's own words: {own}" if own else "")


def no_reply(gh=None) -> str:
    """R377: gh ran and ended with no HTTP answer. Never as a number of GitHub's, and with gh's own last words."""
    why = getattr(gh, "why", "") or ""
    return why if why.startswith(GAVE_NONE) else GAVE_NONE


def no_road() -> str:
    """R377: no answer came. The road to GitHub is as likely as GitHub's own side, and both are said, in the same words
    where the login is asked (check_gh_road) and at every later call."""
    return came_back("GitHub", f"{BOTH_SIDES} often clears within minutes",
                     "this computer's road to GitHub (its network, a proxy) must let gh through, or GitHub's side must be "
                     "up again (https://www.githubstatus.com says when)")


def code_said(s: int, gh=None) -> str:
    """R377: an answer's number for the brackets of a line. No answer has none, so it is said in words, never "HTTP 0"."""
    return f"HTTP {s}" if s else {"late": "no answer in time", "unread": "an answer that could not be read",
                                  "unasked": "not asked"}.get(answer_kind(s, gh), "no answer")


def answer_told(s: int, gh=None) -> str:
    """R377: the number and what it was (answer_named); with no answer there is no number to give."""
    return (f"HTTP {s}: " if s else "") + answer_named(s, gh)


def refused(s: int) -> str:
    """R377: with no answer read, a write is not known to be refused."""
    return "GitHub refused" if s else "GitHub gave no clear answer to"


def answer_kind(s: int, gh=None) -> str:
    """R231: the one reading of an answer of GitHub's by what it was; github_next (a stop's words) and answer_named (a
    warning's or a line's) both name it from here. The limit is read first (R179)."""
    if spent(gh, s):
        return "limit"
    if s == 0 and getattr(gh, "late", 0):  # R261: gh gave no answer within its limit; its words are gh.why
        return "late"
    if s == 0 and getattr(gh, "unread", False):  # R353: GitHub did answer, and its text could not be read
        return "unread"
    why = getattr(gh, "why", "")
    if s == 0 and why and not why.startswith(GAVE_NONE):  # R377: gh was not started, or has no login: no call was sent
        return "unasked"
    return {429: "calls", 401: "login", 404: "access", 403: "rights", 0: "none"}.get(
        s, "unheld" if 200 <= s < 300 else "github")


def answer_named(s: int, gh=None) -> str:
    """R231: GitHub's answer by what it was, in a few words, for a warning or a line that carries its number; no step
    is said that is not read."""
    kind = answer_kind(s, gh)
    if kind == "limit":
        return (f"GitHub's API limit for this login is spent until {gh.limited_until.strftime('%H:%MZ')}, and it comes "
                "back by itself then")
    return {"calls": "GitHub refused for too many calls and named no time; that clears by itself",
            "login": "GitHub refused the login gh saved for this tool",
            "access": "not there for this login: no access to it, or it was renamed or removed",
            "rights": "GitHub refused this login: the account gh is logged in as lacks the rights for it",
            "none": f"{no_reply(gh)}; that is {BOTH_SIDES}",  # R377: never as gh's own words
            "unasked": "GitHub was not asked: " + getattr(gh, "why", ""),  # R377
            "late": getattr(gh, "why", ""),  # R261
            "unread": getattr(gh, "why", ""),  # R353
            "unheld": "GitHub's answer did not hold what was asked",
            }.get(kind, "an answer from GitHub's own side, which often clears within minutes")


def github_next(s: int, repo: str, cmd: str = "run the same command again", gh=None) -> str:
    """Rule 7: GitHub's answer, by its code. The API limit is read first (2026-11-24): a
    403 or 429 that GitHub gave for a spent limit says the limit and its time, never rights. A 401 is the saved login
    refused; a 404 is no access to the repository, or it was renamed or removed; any other 403 is rights. Anything
    else may clear by itself."""
    until = getattr(gh, "limited_until", None)
    kind = answer_kind(s, gh)  # R231: the one reading
    if kind == "limit":
        return (f"{limit_words(until)}. Running it before then changes nothing. Your next step: wait until "
                f"{until.strftime('%H:%MZ')} first; then {cmd}")
    if kind == "late":  # R261: the call, its limit, what it changed, and the late call's one next step
        return f"{gh.why}. Your next step: {late_step(cmd)}"
    if kind == "unread":  # R353: the call, what GitHub said, what it may have changed, and what may spoil its answers
        return (f"{gh.why}. Your next step: {cmd}; if this same line comes back, check that your terminal's language "
                "setting is a UTF-8 one, and that nothing between this computer and GitHub (a network's sign-in page, "
                f"a proxy) changes GitHub's answers, first; then {cmd}")
    if kind == "calls":
        return came_back("GitHub", "GitHub refused for too many calls (HTTP 429) and named no time; that clears by "
                         "itself", "GitHub must take calls from this login again")
    if kind == "login":
        host = getattr(gh, "host", None)
        step = login_step(host) if host is not None else f"{C0}gh auth login{C1}"
        return (f"GitHub refused the login gh saved for this tool (HTTP 401): GitHub no longer takes it, and running "
                f"it again changes nothing. Your next step: in your own terminal, log in to GitHub again as yourself, "
                f"{step}, first; then {cmd}")
    if kind == "access":
        return (f"GitHub answered that {repo} is not there for this login (HTTP 404): the account gh is logged in as "
                f"(named by look) has no access to it, or it was renamed or removed, and running it again changes "
                f"nothing. Your next step: check {repo}'s name on GitHub and that this account can open it, first; "
                f"then {cmd}")
    if kind == "rights":
        return (f"GitHub refused this login (HTTP 403), and running it again changes nothing. Your next step: give the "
                f"account gh is logged in as (named by look) admin rights on {repo} first; then {cmd}")
    if kind == "unasked":  # R377
        return f"GitHub was not asked: {gh.why}. " + (f"Your next step: {late_step(cmd)}" if gh.why.startswith(LATE)
                                                      else settle_first(cmd))
    if kind == "none":  # R377: what happened, gh's own words, and the road as well as GitHub's side
        return f"{no_reply(gh)}. {no_road()}"
    return came_back("GitHub", "trouble on GitHub's side often clears within minutes",
                     "GitHub must answer again (https://www.githubstatus.com says when)")


def unit_next(unit: str, read: tuple[str, str], cmd: str) -> str:
    """Rule 7: after a unit told to stop: a stop in progress ends by itself within systemd's stop timeout; a read
    with no answer and a unit that reads running after its stop each name what must change first."""
    if read[0] == "unread":
        return settle_first(cmd)
    return came_back(unit, "a stop in progress ends by itself within systemd's stop timeout, 90 seconds unless the "
                     "unit sets another", f"what keeps {unit} running must end (systemd's own status of it names "
                     f"that); then {cmd}")


def gh_environ(env, config_dir: str) -> dict:
    """R144: the environment the tool's own gh runs with: the person's, without GH_NOT_HANDED, and with the one place
    its saved login is read from. Proxy and certificate settings stay as the person has them."""
    out = {k: v for k, v in c_language(env).items() if k not in GH_NOT_HANDED}
    out["GH_CONFIG_DIR"] = config_dir
    out["DBUS_SESSION_BUS_ADDRESS"] = NO_BUS  # R160
    return out


class Out(str):
    """R168 (family rule 30's last paragraph, "a warning is not part of the answer"): what a program wrote on standard
    output, the answer every parse reads, with what it wrote on standard error kept beside it (`err`). A warning on
    standard error (seen: "sudo: unable to resolve host NAME: ...", the command run and its exit passed on) never
    reaches a parse. Both streams are read only through `said()`: the words shown at a refusal, and the few answers a
    program writes on standard error, each named where it is read."""
    err: str
    timed_out: int = 0  # R254: the call ran out of the tool's time limit, in seconds (Host's runs); 0: it did not
    found: str = ""  # R261: a program that could not be started although PATH holds it: where; "" for any other answer

    def __new__(cls, out: str = "", err: str = ""):
        o = super().__new__(cls, out)
        o.err = err
        return o


RAN_OUT: list[int] = []  # R264: the limits, in seconds, of this run's calls that ran out of time (one process, one run)


def ran_out(e: subprocess.TimeoutExpired, timeout: int) -> "Out":
    """R254: a call that ran out of the tool's time limit keeps exit 127 for every caller, as before, and is marked as
    that (`timed_out`), so the words never call it a program that could not be found. R267: its words are the tool's
    own, with the program and the limit, never Python's, and say so where it was asked to do something."""
    call = LateCall(timeout)
    call.words = ran_out_words(e.cmd, timeout)
    o = Out("", call.words)
    o.timed_out = timeout
    RAN_OUT.append(call)  # R264: settle_first reads it
    return o


class LateCall(int):
    """R267: one call that ran out of time: its limit in seconds, its words, and whether a line has carried them."""
    words = ""
    told = False


def with_late_words(kind: str, text: str) -> str:
    """R267: a late program is never silent. The words of each late call that no line has carried yet go with the next
    line that is not ok, or that says something was not read; a line that says them itself is left as it is."""
    waiting = [c for c in RAN_OUT if getattr(c, "words", "") and not c.told]
    if not waiting or kind == "ok" and "not read" not in text and "could not be read" not in text:
        return text
    for c in waiting:
        c.told = True
    todo = [x for x in dict.fromkeys(c.words for c in waiting)
            if not ("did not answer in time" in text and re.search(rf"\b{re.escape(x.split(' ', 1)[0])}\b", text))]
    return text + (f" (before this line, {'; '.join(todo)})" if todo else "")


# R267: the programs, and for a program of many words its word after the name, that the tool asks only to read. Any other
# was asked to do something, and one that gave no answer in time may still have done it.
ONLY_READS = frozenset({"atq", "cat", "diskutil", "dpkg-query", "getent", "id", "netstat", "pgrep", "pmset", "rpm", "sha256sum",
                        "stat", "sw_vers", "sysctl", "systemd-detect-virt", "test", "true", "uname", "Runner.Listener",
                        "journalctl", "busctl call", "busctl get-property", "docker ps", "podman ps", "gh api", "gh auth",
                        "launchctl list", "systemctl is-active", "systemctl is-enabled", "systemctl list-unit-files",
                        "systemctl list-units", "systemctl show", "systemctl --version"})
TWO_WORDS = ("busctl", "docker", "gh", "launchctl", "podman", "systemctl")


def asked_of(argv) -> tuple[str, bool]:
    """R267: the program a call asked, as a person knows it (sudo and env, which only start it, left out), and whether it
    was asked only to read."""
    a = [str(x) for x in (argv if isinstance(argv, (list, tuple)) else [argv])]
    if a[:1] == ["sudo"] and len(a) > 2:
        a = a[4:] if a[2] == "-u" else a[2:]
        a = a[1:] if a[:1] == ["--"] else a
    if a == ["true"]:  # sudo alone was asked: whether it needs the password
        return "sudo", True
    if a[:1] == ["env"]:
        a = a[2:] if a[1:2] == ["-i"] else a[1:]
        while a and re.match(r"\w+=", a[0]):
            a = a[1:]
    if a[:2] == ["sh", "-c"]:  # the two scripts this tool hands sh only read whether a path is there
        return ("test" if a[2:3] == [TEST_SH] else "sh"), True
    name = os.path.basename(a[0]) if a else ""
    if name in TWO_WORDS:
        name = " ".join([name] + [x for x in a[1:] if not x.startswith("--") or x == "--version"][:1])
    return name, name in ONLY_READS or (name == "find" and not {"-delete", "-exec", "-execdir"} & set(a))


def ran_out_words(argv, timeout: int) -> str:
    """R267: the words for a call that ran out of the tool's time limit."""
    name, reads = asked_of(argv)
    return (f"{name} did not answer in time (no answer within {timeout} second{'' if timeout == 1 else 's'})"
            + ("" if reads else ", and what it was asked to do may still have been done"))


def late(out) -> int:
    """R266 (an error is never an absence): the seconds a call ran out of the tool's time limit, 0 when it answered.
    A late call's exit 127 and empty output are never its program's answer: a caller reads this first."""
    return getattr(out, "timed_out", 0) or 0


def late_words(what: str, out, then: str = "so its answer was not read") -> str:
    """R266: the words for a read whose program did not answer in time: what was asked, the limit, and that nothing
    was taken from it."""
    n = late(out)
    return f"{what} did not answer in time (no answer within {n} second{'' if n == 1 else 's'}), {then}"


def not_started(e: OSError, argv: list[str], env) -> "Out":
    """R261: a program that could not be started keeps exit 127 for every caller, as before. Python raises the same
    exception, naming the same program, for a program that is not on PATH and for one whose first line names an
    interpreter that is not there (seen 2026-12-10, Python 3.12.3: FileNotFoundError, errno 2, the name as given);
    only PATH tells them apart, so where PATH holds the program it is marked as found (`found`), and the words never
    call it not found."""
    o = Out("", str(e))
    name = str(argv[0]) if argv else ""
    path = (env if env is not None else os.environ).get("PATH")
    look = (lambda n: whole_path(n, windows_folders(), path or "")) if os.name == "nt" else (lambda n: shutil.which(n, path=path))
    o.found = (look(name) or "") if name and os.sep not in name else (
        name if name and os.path.exists(name) else "")
    return o


def answer_of(p: subprocess.CompletedProcess) -> "Out":
    """Rule 31 (vi): a program's two streams, read as bytes and decoded here, so a carriage return comes as the
    program wrote it (text mode makes a lone CR a line feed before any split) and a byte that is not UTF-8 comes as a
    lone surrogate, shown changed where it is printed."""
    def text(b: bytes | str | None) -> str:  # str only where a test's stand-in for subprocess.run answers in text
        return b if isinstance(b, str) else (b or b"").decode("utf-8", "surrogateescape")
    return Out(text(p.stdout), text(p.stderr))


def said(out: str) -> str:
    """R168: both streams of a run (standard output, then standard error): for words shown to the person, and for an
    answer a program gives on standard error (named at each use). A plain string is itself."""
    err = getattr(out, "err", "")
    if not err:
        return str(out)
    return str(out) + ("" if not out or out.endswith("\n") else "\n") + err



def admin_cwd(argv: list[str]) -> dict:
    """R136 (seen 2026-11-25): an admin step starts in /, a folder every user may enter. Started from the person's
    working folder (a home is closed to other users on a stock Ubuntu 24.04), a command run as the runner user fails
    on that folder (find: "Failed to restore initial working directory") and hides any failure of its own. Every
    admin command of this tool names absolute paths, or changes folder itself first."""
    return {"cwd": "/"} if argv[:1] == ["sudo"] else {}


def names_elsewhere(attributes: int, tag: int) -> bool:
    """Whether a Windows name points elsewhere (a symbolic link, a junction): a reparse point (0x400) whose tag has the
    name-surrogate bit (0x20000000). Not every reparse point does: a file or folder kept in a cloud (a OneDrive
    placeholder in a Desktop or Documents folder) is one too, and is the person's own, not a pointer to another name."""
    return bool(attributes & 0x400 and tag & 0x20000000)


def open_no_link(path: str, flags: int) -> int:
    """R284: a file opened by its own name and never through a link there: a planted link is refused (ELOOP), its
    target never opened. A file made here is its owner's alone (600). Linux and macOS: O_NOFOLLOW. Windows has no such
    flag: there the name itself is opened, not what it points at (FILE_FLAG_OPEN_REPARSE_POINT), then read for what it
    is; any name that points elsewhere (a link, a junction: names_elsewhere) is closed again and refused."""
    if os.name != "nt":
        return os.open(path, flags | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                              wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE
    k.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    how = flags & (os.O_RDONLY | os.O_WRONLY | os.O_RDWR)
    access = {os.O_RDONLY: 0x80000000, os.O_WRONLY: 0x40000000, os.O_RDWR: 0xC0000000}[how] | 0x80  # and its attributes
    make = 1 if flags & os.O_CREAT else 3  # CREATE_NEW (never over a name that is there, a link's too), OPEN_EXISTING
    h = k.CreateFileW(path, access, 7, None, make, 0x00200000 | 0x02000000, None)  # the name itself; a folder's too
    if h in (None, wintypes.HANDLE(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        tag = (wintypes.DWORD * 2)()  # FILE_ATTRIBUTE_TAG_INFO: its attributes, and what kind of pointer it is
        if not k.GetFileInformationByHandleEx(h, 9, tag, ctypes.sizeof(tag)):
            raise ctypes.WinError(ctypes.get_last_error())
        if names_elsewhere(tag[0], tag[1]):
            raise OSError(errno.ELOOP, "a link, not a file", path)
        if tag[0] & 0x10:
            raise IsADirectoryError(errno.EISDIR, "a folder, not a file", path)
        return msvcrt.open_osfhandle(h, how | os.O_BINARY)  # the descriptor owns the handle from here
    except OSError:
        k.CloseHandle(h)
        raise


# R300: one admin step at a time, and none is ever ended by this tool. "now": the step at work, as the record holds it from
# before it starts (its words and the moment; then sudo's process and what tells that process from a later one of the same
# number); "late": the step of this run that outlived its limit, after which this run starts no other; "earlier": one that a
# run before this one left at work; "left": the processes not waited for.
_STEP = {"now": None, "known": False, "late": None, "earlier": None, "left": []}


class StillAtWork(Exception):
    """R300: an admin step was asked for while a late one of this run may still be at work: none is started, and the command
    ends at the one stop that says so (record_guard)."""


def admin_step(argv: list[str]) -> bool:
    """R300: a step run by sudo as another user; `sudo -n true`, which asks only whether sudo needs the password, is none."""
    return argv[:2] == ["sudo", "-n"] and argv[2:] != ["true"]


def step_words(argv) -> str:
    """R300: an admin step as the person would type it, short enough for a line; no step holds a secret (INV2)."""
    text = "sudo " + shlex.join(str(x) for x in list(argv)[2:]).replace("\n", "\\n").replace("\t", "\\t")
    return text if len(text) <= 100 else text[:97] + "..."


def own_group() -> dict:
    """R300: how an admin step is started: as a process group of its own, still of this terminal, where sudo keeps the
    password it was given. A Ctrl-C, and the hang-up of a terminal that is closed, go to the group in front of the person,
    which is this tool's, so neither reaches the step, not even a program that asks for those signals itself. Seen
    2026-12-13 on a stock Ubuntu 24.04.5 guest with real sudo: without this, each of the two cut the step partway."""
    return {"process_group": 0} if sys.version_info >= (3, 11) else {"preexec_fn": os.setpgrp}


def no_window() -> dict:
    """G8.48: on Windows, a program this tool starts to read its answer gets no window. The watch's task has none of its own,
    so without this a black window would open and close on the person's screen for each program it asks, every five minutes."""
    return {"creationflags": 0x08000000} if os.name == "nt" else {}  # CREATE_NO_WINDOW


def windows_folders() -> list[str]:
    """Windows' own program folders, from its own answer and no setting of the person's; [] on every other system."""
    if os.name != "nt":
        return []
    import ctypes
    buf = ctypes.create_unicode_buffer(300)
    if not ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf)):
        return []
    return [buf.value, ntpath.join(buf.value, "WindowsPowerShell", "v1.0"), ntpath.dirname(buf.value)]


def whole_path(name: str, first: list[str], path: str, there=os.path.isfile, join=ntpath.join) -> str | None:
    """G8.51: the whole path of a program on Windows: Windows' own folders, then the PATH's in their order, and only an .exe.
    Windows itself would look in the folder the command was typed in before its own, and that folder may be a repository
    somebody else wrote: a whoami.exe in it would run with the person's rights, at setup an administrator's. So a PATH entry
    that is empty or not a whole path (it means that folder too) is passed over."""
    file = name if name.lower().endswith(".exe") else name + ".exe"
    for d in [*first, *(x.strip('"') for x in path.split(";"))]:
        if re.match(r"[A-Za-z]:[\\/]|\\\\[^\\/]", d) and there(join(d, file)):
            return join(d, file)
    return None


SAME_FOR_ALL = ("systemroot", "windir", "systemdrive", "programdata", "allusersprofile", "public", "programfiles", "programfiles(x86)",
                "programw6432", "commonprogramfiles", "commonprogramfiles(x86)", "commonprogramw6432")  # Windows gives each account the same


def path_for_jobs(path: str, known: dict, env) -> str:
    """G8.87: the PATH of every account as the runner's account gets it. A name in it (%NAME%) is filled in only where it is the
    same for each account: from what Windows keeps for all (`known`), or one of its own folders. An entry with any other name,
    such as %USERPROFILE%, means the person's folder to the person and another one to the runner: it is left out. So is an entry
    inside a person's folder, which the runner's account cannot open."""
    mine = {k.lower(): v for k, v in env.items()}
    same = {**{k: mine[k] for k in SAME_FOR_ALL if k in mine}, **{k.lower(): v for k, v in known.items()}}
    people = ntpath.normcase(ntpath.dirname(mine.get("userprofile") or "")).rstrip("\\") + "\\"
    public = ntpath.normcase(mine.get("public") or "\\").rstrip("\\") + "\\"
    out = []
    for d in path.split(";"):
        for _ in range(3):  # a name's value may hold a name itself
            d = re.sub(r"%([^%]+)%", lambda m: same.get(m[1].lower(), m[0]), d)
        at = ntpath.normcase(d.strip('"')).rstrip("\\") + "\\"
        if not re.search(r"%[^%]+%", d) and (len(people) < 5 or not at.startswith(people) or at.startswith(public)):
            out.append(d)
    return ";".join(out)


def program(argv: list[str], env=None) -> list[str]:
    """G8.51: the same words with the program's whole path on Windows; as they are on every other system. One that is not
    there keeps a whole path of Windows' own folder, so that starting it fails and nothing else is looked for."""
    if os.name != "nt" or not argv or re.search(r"[\\/:]", argv[0]):
        return argv
    first = windows_folders()
    found = whole_path(argv[0], first, (env if env is not None else os.environ).get("PATH") or "")
    return [found or ntpath.join(first[0] if first else "C:\\Windows\\System32", argv[0]), *argv[1:]]


NOT_FROM_HERE = "NoDefaultCurrentDirectoryInExePath"


def never_from_here(env, system: str = os.name) -> None:
    """G8.51: on Windows this run, and through it each program it starts, is told not to look for programs in the folder it
    stands in: a program of ours that starts another by its bare name would look there. Whole paths do not need it."""
    if system == "nt":
        env[NOT_FROM_HERE] = "1"


def started_at(host: "Host", pid: int) -> tuple[str, bool]:
    """R300: when a process began, as the kernel counts it (field 22 of its stat): with the boot's own id, this tells a
    process from a later one of the same number. "" where no such process is there (an ended one not yet collected
    included). Beside it, whether the system has stopped it (field 3: T, or t)."""
    rest = words_of((host.read(f"/proc/{pid}/stat") or "").rsplit(")", 1)[-1])
    return (rest[19], rest[0] in ("T", "t")) if len(rest) > 19 and rest[0] not in ("Z", "X") else ("", False)


def step_begun(host: "Host", argv) -> None:
    """R300: written before the step starts, with no process yet, so a run cut in that very moment leaves it too."""
    _STEP["now"] = {"what": step_words(argv), "at": host.now().strftime("%Y-%m-%dT%H:%M:%SZ"), "boot": boot_id(host)}
    step_saved(host)


def step_known(host: "Host", pid: int) -> None:
    """R300: the step has started: its process, and when that began."""
    _STEP["now"] = {**_STEP["now"], "pid": pid, "start": started_at(host, pid)[0]}
    step_saved(host)


def step_over(host: "Host") -> None:
    _STEP["now"] = None
    step_saved(host)


def step_saved(host: "Host") -> None:
    """R300: the record says which step is at work (save_state puts it there, whichever copy of the record its caller
    holds). Only a record that is there, and only under this tool's lock; one that cannot be written never stops a step."""
    _STEP["known"] = True
    if not lock_mine() or not os.path.lexists(state_path(host)):
        return
    try:
        save_state(host, load_state(host))
    except (OSError, RecordUnread):
        pass


def step_in_record(data: dict) -> dict:
    """R300: the record as it is to be written: the step at work now, or none (a copy of it an earlier line read may say
    otherwise)."""
    if not _STEP["known"] or (data.get("begun") or {}).get("step") == _STEP["now"]:
        return data
    begun = {k: v for k, v in (data.get("begun") or {}).items() if k != "step"}
    if _STEP["now"]:
        begun["step"] = _STEP["now"]
    return {**{k: v for k, v in data.items() if k != "begun"}, **({"begun": begun} if begun else {})}


def step_found(host: "Host", step: dict) -> dict:
    """R300: the process of a step whose record names none (the run was cut in the moment between the two writes): the one
    that sudo was started as, by its own words; of two with the same words, sudo's own second one, the first that began."""
    found = []
    for n in host.listdir("/proc"):
        if n.isascii() and n.isdigit():
            argv = (host.read(f"/proc/{n}/cmdline") or "").split("\0")[:-1]
            if admin_step(argv) and step_words(argv) == step.get("what"):
                found.append((started_at(host, int(n))[0], int(n)))
    found = sorted((int(start), pid) for start, pid in found if start)
    return {"pid": found[0][1], "start": str(found[0][0])} if found else {}


def step_state(host: "Host", step: dict) -> str:
    """R300: what the step the record names does now, the same process of the same boot: "at work", "stopped" (it goes on
    by nothing this tool or a wait does), "unread" (its process is not known and this system shows no other account's), or
    "" where it is through, or never began. A step that asks at the terminal is stopped too, but only while the run that
    started it lasts: the system ends it with that run (seen on a stock Ubuntu 24.04.5), so only a later run says
    "stopped"."""
    if step.get("boot") != boot_id(host):
        return ""
    if not step.get("start"):
        if not started_at(host, 1)[0]:
            return "unread"
        step.update(step_found(host, step))
    start, stopped = started_at(host, step.get("pid") or 0)
    if not start or start != step.get("start"):
        return ""
    return "stopped" if stopped else "at work"


def step_next(step: dict, after: str = "", stopped: bool = False) -> str:
    """R300: what the person does, with the way out where waiting is none: a restart ends the step, and the next run reads
    in the record that this is another boot."""
    if stopped:
        return f"Your next step: restart this computer, which ends that step; then run the same command again{after}"
    pid = step.get("pid")
    see = f" ({C0}ps -p {pid}{C1} lists it until then)" if pid else ""
    return (f"Your next step: wait until it is through{see}; then run the same command again{after}. If it never comes "
            "through, restart this computer: that ends the step, and the same command then goes on")


def step_stop(step: dict) -> str:
    """R300: the last words of a run with an admin step that outlived its limit, or that was at work at the person's
    Ctrl-C (no limit)."""
    n = step["limit"]
    was = f"did not answer in time (no answer within {n} second{'' if n == 1 else 's'})" if n else "was at work then"
    return (f"the admin step {step['what']} {was}. This tool did not end it, and closing this terminal may not end it either: it "
            "may still be at work, so no other admin step was started after it. "
            + step_next(step, ": what was done is read back, never done twice" if n else
                        "; doctor finishes or undoes a half-done step"))


def step_cut(host: "Host", argv, p, e: KeyboardInterrupt) -> None:
    """R300: the person pressed Ctrl-C while an admin step was at work. The tool stops at once and the step goes on: the
    record names it, the rest of this run (what it tidies up on its way out) starts no other, and main says it."""
    if p is not None and p.poll() is not None:  # it ended in the same moment
        step_over(host)
        return
    pid = p.pid if p is not None else step_found(host, _STEP["now"]).get("pid")
    if pid is None:  # not started, as far as is seen; its words stay in the record, so the next run looks again
        return
    step_known(host, pid)  # again, where the Ctrl-C came while the record was being written
    if p is not None:
        _STEP["left"].append(p)
    e.admin_step = {"what": step_words(argv), "pid": pid, "limit": None}
    if _GUARD["depth"]:
        _STEP["late"] = {**e.admin_step, "cut": e}


def steps_afresh() -> None:
    """R300: each command begins with no step of its own."""
    _STEP.update(now=None, known=False, late=None, earlier=None)
    _STEP["left"] = [p for p in _STEP["left"] if p.poll() is None]


def earlier_step(host: "Host", name: str, rep: "Report") -> bool:
    """R300: a step that an earlier run left at work is seen before anything is started beside it. True: this command would
    act, so it stops here. status, look and the others that only read go on, and start no admin step while it stands."""
    step = (load_state(host).get("begun") or {}).get("step")
    if not isinstance(step, dict):
        return False
    state = step_state(host, step)
    if not state:  # it is through, or the computer restarted since: the record says so from here
        if lock_mine():
            step_over(host)
        return False
    _STEP["earlier"] = step
    words = {"at work": "an admin step of an earlier run of this tool is still at work here: {what}, begun at {at}",
             "stopped": "an admin step of an earlier run of this tool was stopped by the system here, and it will not end by "
                        "itself: {what}, begun at {at}",
             "unread": "could not tell whether an admin step of an earlier run of this tool is still at work here: {what}, of "
                       "{at} (this system hides other accounts' processes)"}[state].format(what=step.get("what"), at=step.get("at"))
    if name not in ("setup", "uninstall", "drain", "resume", "doctor"):
        if name != "watch":
            rep.warn(words + ": this command starts no admin step beside it, so what it would read that way is not read")
        return False
    rep.stop(words + ". Nothing was started beside it, and nothing was changed. " + step_next(step, stopped=state != "at work"))
    return True


def home_folder(path: str) -> None:
    """R343: a folder of this tool's in the person's home, there after this. Theirs alone by its mode, but on Windows no mode
    is asked for: Python there writes a closed access list for exactly 700, naming the folder's owner and not the person, and
    what an administrator's window makes is owned by the administrators. Without one it takes the home's own list."""
    if sys.platform == "win32":
        os.makedirs(path, exist_ok=True)
    else:
        os.makedirs(path, mode=0o700, exist_ok=True)


class Host:
    """The computer, read through these few calls so tests can stand in for it."""

    read_by = None  # R291: (the monotonic second all reads must end by, the most seconds one may take), or no such end

    def which(self, name: str) -> str | None:
        if os.name == "nt":  # G8.51: never from the folder this command was typed in
            return whole_path(name, windows_folders(), os.environ.get("PATH") or "")
        return shutil.which(name)

    def environ(self):
        """The environment this run of the tool was started with (the person's shell, or the watch's unit)."""
        return os.environ

    def gh_env(self) -> dict:
        """R144: every gh call of the tool reads the saved login from the same place: the one setup or look kept in
        the tool's state, else where this environment says gh keeps it."""
        kept = getattr(self, "gh_place", None) or (load_state(self).get("gh") or {}).get("config_dir")
        env = self.environ()
        return gh_environ(env, kept or gh_config_dir(env, self.home()))

    def run(self, argv: list[str], timeout: int = 20) -> tuple[int, str]:
        """R168: the answer is what the program wrote on standard output; standard error is kept beside it (Out).
        R172: in the C language, so the words read are the same whatever the person's language. Rule 31 (vi),
        2026-11-24: an answer that is not UTF-8 (a file's name a job left) is read with each such byte
        as a lone surrogate, never a traceback; plain() shows it changed where it is printed. Every subprocess.run of
        this tool that reads an answer does the same."""
        env = self.gh_env() if argv[:1] == ["gh"] else c_language(os.environ)  # R144
        if admin_step(argv):  # R300
            return self.admin(argv, None, timeout, env)
        if self.read_by:
            if time.monotonic() >= self.read_by[0]:
                return 127, Out("", "not asked: the time for these reads was over")
            timeout = min(timeout, self.read_by[1])
        try:
            p = subprocess.run(program(argv), capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, env=env,
                               **admin_cwd(argv), **no_window())
            return p.returncode, answer_of(p)
        except subprocess.TimeoutExpired as e:  # R254
            return 127, ran_out(e, timeout)
        except OSError as e:  # R261: not found, or found and not started: apart
            return 127, not_started(e, argv, env)
        except subprocess.SubprocessError as e:
            return 127, Out("", str(e))

    def admin(self, argv: list[str], input: str | None, timeout: int, env: dict) -> tuple[int, str]:
        """R300: an admin step, never ended by this tool. At its limit the tool stops waiting and the step goes on to its
        own end: its answer goes to files with no name, so nothing it writes breaks on a reader that left, and `input`
        goes by a pipe (INV2). A step is in the record from before it starts until it ends, so a later run sees it even
        where this one was cut."""
        p = None
        step_begun(self, argv)
        try:
            with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
                try:
                    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL if input is None else subprocess.PIPE, stdout=out,
                                         stderr=err, env=env, **admin_cwd(argv), **own_group())
                    step_known(self, p.pid)
                    if input is not None:
                        try:  # what the tool hands a step fits a pipe's own buffer, so this never waits for the step
                            p.stdin.write(input.encode("utf-8", "surrogateescape"))
                            p.stdin.close()
                        except OSError:  # the step ended, or closed its input, before it read: its answer says so
                            pass
                    try:
                        p.wait(timeout)
                    except subprocess.TimeoutExpired as e:
                        _STEP["left"].append(p)  # held, so Python never ends or forgets it while this run lasts
                        return 127, ran_out(e, timeout)
                    step_over(self)
                except KeyboardInterrupt as e:
                    step_cut(self, argv, p, e)
                    raise
                out.seek(0)
                err.seek(0)
                return p.returncode, answer_of(subprocess.CompletedProcess(argv, p.returncode, out.read(), err.read()))
        except OSError as e:  # R261: not found, or found and not started: apart
            step_over(self)
            return 127, not_started(e, argv, env)

    def run_own(self, argv: list[str], timeout: int = 20) -> tuple[int, str]:
        """R160: one read only, with this run's own environment unchanged (the person's shell, its session bus too):
        where gh keeps a login the tool's own gh cannot read. Never a call whose answer the tool acts on."""
        try:
            p = subprocess.run(program(argv), capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, **no_window())
            return p.returncode, answer_of(p)
        except subprocess.TimeoutExpired as e:  # R254
            return 127, ran_out(e, timeout)
        except OSError as e:  # R261
            return 127, not_started(e, argv, None)
        except subprocess.SubprocessError as e:
            return 127, Out("", str(e))

    def run_in(self, argv: list[str], input: str, timeout: int = 600) -> tuple[int, str]:
        """Like run(), with `input` on standard input: the only way a secret reaches another program (INV2)."""
        env = self.gh_env() if argv[:1] == ["gh"] else c_language(os.environ)  # R144, R172
        if admin_step(argv):  # R300
            return self.admin(argv, input, timeout, env)
        try:
            p = subprocess.run(program(argv), input=None if input is None else input.encode("utf-8", "surrogateescape"),
                               capture_output=True, timeout=timeout, env=env, **admin_cwd(argv), **no_window())
            return p.returncode, answer_of(p)
        except subprocess.TimeoutExpired as e:  # R254
            return 127, ran_out(e, timeout)
        except OSError as e:  # R261
            return 127, not_started(e, argv, env)
        except subprocess.SubprocessError as e:
            return 127, Out("", str(e))

    def owner_of(self, path: str) -> str:
        """G8.53: the account number that owns a file on Windows, read from the name itself and never through a link; "" where
        it could not be read, which is never anyone's."""
        if os.name != "nt":
            return ""
        import ctypes
        from ctypes import wintypes
        k, a = ctypes.WinDLL("kernel32"), ctypes.WinDLL("advapi32")
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k.CreateFileW.restype = wintypes.HANDLE
        k.CloseHandle.argtypes, k.LocalFree.argtypes = [wintypes.HANDLE], [wintypes.LPVOID]
        p = ctypes.POINTER(wintypes.LPVOID)
        a.GetSecurityInfo.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD, p, p, p, p, p]
        a.ConvertSidToStringSidW.argtypes = [wintypes.LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
        h = k.CreateFileW(path, 0x20000, 7, None, 3, 0x00200000 | 0x02000000, None)  # its rights alone; the name itself
        if h in (None, wintypes.HANDLE(-1).value):
            return ""
        sid, held, text = wintypes.LPVOID(), wintypes.LPVOID(), wintypes.LPWSTR()
        try:
            if a.GetSecurityInfo(h, 1, 1, ctypes.byref(sid), None, None, None, ctypes.byref(held)) != 0:
                return ""
            if not a.ConvertSidToStringSidW(sid, ctypes.byref(text)):
                return ""
            return text.value or ""
        finally:
            k.CloseHandle(h)
            k.LocalFree(held)
            k.LocalFree(ctypes.cast(text, wintypes.LPVOID))

    def run_env(self, argv: list[str], env: dict, cwd: str, timeout: int = 600) -> tuple[int, str]:
        """G8.52: a program with an environment built by name and a folder to start in (the runner's own configuration on
        Windows, where no shell stands between that could read a secret from standard input into it)."""
        try:
            p = subprocess.run(program(argv), capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, env=env, cwd=cwd,
                               **no_window())
            return p.returncode, answer_of(p)
        except subprocess.TimeoutExpired as e:  # R254
            return 127, ran_out(e, timeout)
        except OSError as e:  # R261
            return 127, not_started(e, argv, env)

    def read(self, path: str) -> str | None:
        try:
            with open(path, encoding="utf-8", errors="replace", newline="") as f:  # rule 31 (vi): a CR as written
                return f.read()
        except OSError:
            return None

    def read_checked(self, path: str) -> tuple[str | None, str | None]:
        """R136 (item 4): (text, why it could not be read); a file that is not there is (None, None)."""
        try:
            with open(path, encoding="utf-8", errors="replace", newline="") as f:
                return f.read(), None
        except FileNotFoundError:
            return None, None
        except OSError as e:
            return None, str(e)

    def write_text(self, path: str, text: str) -> None:
        """A small file written whole (a reader never sees half of it), readable by every user."""
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o644)
        put_in_place(tmp, path)

    def listdir(self, path: str) -> list[str]:
        try:
            return sorted(os.listdir(path))
        except OSError:
            return []

    def there(self, path: str) -> bool | None:
        """As this user, with no admin rights: True, False, or None when it could not be told (rule 6)."""
        try:
            os.stat(path)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return None

    def isdir(self, path: str) -> bool:
        """A folder itself, never a link to one (R136: a name of ours that is not what we made stays)."""
        return os.path.isdir(path) and not os.path.islink(path)

    def listdir_or_none(self, path: str) -> list[str] | None:
        """[] when the folder is not there; None when it could not be read (rule 6: never read as empty)."""
        try:
            return sorted(os.listdir(path))
        except FileNotFoundError:
            return []
        except OSError:
            return None

    def system(self) -> str:
        return system_name()

    def machine(self) -> str:
        return machine_name()

    def cpu_count(self) -> int | None:
        return os.cpu_count()

    def uid(self) -> int:
        return os.getuid()

    def groups(self) -> list[str]:
        names = []
        for g in os.getgroups():
            try:
                names.append(grp.getgrgid(g).gr_name)
            except KeyError:
                pass
        return names

    home_at = ""  # R398: the folder named with --home

    def home(self) -> str:
        return self.home_at or os.path.expanduser("~")

    def own_home(self) -> tuple[str, str]:
        """R398: this account's own home folder as the system holds it, by the account's number and never from HOME or
        USERPROFILE: (folder, ""), or ("", why it could not be read)."""
        if os.name == "nt":
            import ctypes
            buf = ctypes.create_unicode_buffer(1024)
            rc = ctypes.windll.shell32.SHGetFolderPathW(None, 0x28, None, 0, buf) & 0xffffffff  # CSIDL_PROFILE
            return (buf.value, "") if rc == 0 and buf.value else ("", f"Windows answered 0x{rc:08x}")
        try:
            own = pwd.getpwuid(self.uid()).pw_dir
        except KeyError:
            return "", f"this system knows no account with the number {self.uid()}"
        return own, "" if own else "this system names no home folder for this account"

    def holds_dir(self) -> str:
        """R295: the folder every Windstorm skill keeps its hold files in (docs/HOLD-FILE.md); nothing is made here."""
        return os.path.join(os.environ.get("WINDSTORM_HOME") or os.path.join(self.home(), ".windstorm"), "holds")

    def user(self) -> str:
        return getpass.getuser()

    def account(self) -> str | None:
        """R190: the name of the account this tool runs as, by its number (never from LOGNAME or USER)."""
        try:
            return pwd.getpwuid(self.uid()).pw_name
        except KeyError:
            return None

    def hostname(self) -> str:
        return node_name().split(".")[0] or "computer"

    def state_dir(self) -> str:
        return os.path.join(self.home(), ".minions")

    def record_dir(self) -> str:
        """G6.10, INV6: the person's record of what this tool did, kept by `uninstall` in a folder they own."""
        return os.path.join(self.home(), RECORD_NAME)

    def keep_in_record(self, name: str, text: str, append: bool = True) -> None:
        """Adds `text` to one plain-text file of the record. Raises OSError when it cannot."""
        home_folder(self.record_dir())
        with open(os.path.join(self.record_dir(), name), "a" if append else "w", encoding="utf-8") as f:
            f.write(text)

    def keep_private(self, name: str, data: bytes) -> str:
        """R209: a new file of the person's record, theirs alone from its first byte (600, in a 700 folder), never
        written over (FileExistsError when the name is taken), never through a link. Returns its path."""
        home_folder(self.record_dir())
        path = os.path.join(self.record_dir(), name)
        fd = open_no_link(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)
        return path

    def record_names(self) -> list[str] | None:
        """The names in the person's record; [] when it is not there; None when it could not be read (row R324)."""
        try:
            return os.listdir(self.record_dir())
        except (FileNotFoundError, NotADirectoryError):
            return []
        except OSError:
            return None

    def read_private(self, path: str) -> bytes:
        fd = open_no_link(path, os.O_RDONLY)
        with os.fdopen(fd, "rb") as f:
            return f.read()

    def read_whole(self, path: str) -> bytes | None:
        """R368: a file's own bytes; None when it is not there; OSError when it could not be read."""
        try:
            with open(path, "rb") as f:
                return f.read()
        except FileNotFoundError:
            if os.path.islink(path):
                raise OSError(errno.ENOENT, "a link to a file that is not there", path) from None
            return None

    def write_persons(self, path: str, data: bytes) -> None:
        """R368: a file that is the person's, whole by one rename, with the mode it has (600 for a new one). A link
        stays a link: the file it leads to is written."""
        real = os.path.realpath(path)
        try:
            mode = stat.S_IMODE(os.stat(real).st_mode)
        except FileNotFoundError:
            mode = 0o600
        tmp = f"{real}.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, mode)
            os.replace(tmp, real)
        except BaseException:
            if os.path.lexists(tmp):
                os.unlink(tmp)
            raise

    def delete_persons(self, path: str) -> None:
        os.unlink(path)

    def record_count(self) -> tuple[int, int] | None:
        """(files, lines) in the record; (0, 0) when there is none; None when it could not be read (rule 6)."""
        d = self.record_dir()
        try:  # row R324: never (0, 0) for a folder that could not be read
            os.lstat(d)
        except (FileNotFoundError, NotADirectoryError):
            return 0, 0
        except OSError:
            return None
        try:
            files = [os.path.join(d, x) for x in sorted(os.listdir(d))]
            lines = 0
            for x in files:
                with open(x, encoding="utf-8", errors="replace") as f:
                    lines += sum(1 for _ in f)
            return len(files), lines
        except OSError:
            return None

    def delete_record(self) -> list[str]:
        """R129 (rule 23): only what this tool wrote, by its names; the folder only when empty. Returns the names
        left there that are not this tool's."""
        return delete_ours(self.record_dir(), RECORD_NAMES)

    def ask(self, prompt: str) -> str:
        """A word typed by the person at this terminal; "" when nothing could be read."""
        try:
            return input(prompt)
        except (EOFError, OSError):
            return ""

    def fetch_to(self, url: str, path: str, timeout: int = 60, whole_s: int = 0) -> None:
        """R208: the whole download ends within DOWNLOAD_MAX_S plus one read's wait (`timeout`), so a
        line that trickles never holds a command without end. Each read is ONE read of the socket (read1), its wait
        the time left, never more than `timeout`: a read of a fixed size could wait `timeout` for each byte."""
        limit = whole_s or DOWNLOAD_MAX_S
        end = time.monotonic() + limit
        late = TimeoutError(f"the download took longer than {max(1, limit // 60)} minute{'s' if limit >= 120 else ''}, "
                            "so it was stopped (a slow line); nothing of it is used")
        req = urllib.request.Request(url, headers={"User-Agent": "windstorm-repo-minions/" + VERSION})
        with urllib.request.urlopen(req, timeout=timeout) as r, open(path, "wb") as f:
            sock = getattr(getattr(getattr(r, "fp", None), "raw", None), "_sock", None)
            while True:
                # R208: once an answer with a Content-Length is read whole, http.client closes it and its socket; a
                # timeout set on that socket fails (Bad file descriptor), so the loop ends here, before any is set.
                if r.isclosed():
                    break
                left = end - time.monotonic()
                if left <= 0:
                    raise late
                if sock is not None:
                    sock.settimeout(max(0.05, min(timeout, left)))
                try:
                    chunk = r.read1(1 << 16)
                except (TimeoutError, socket.timeout):
                    if time.monotonic() >= end:
                        raise late from None
                    raise
                if not chunk:
                    break
                f.write(chunk)

    def disk_free(self, path: str) -> tuple[int, int] | None:
        try:
            u = shutil.disk_usage(path)
            return u.free, u.total
        except OSError:
            return None

    def power_now(self) -> tuple[int, int] | None:
        """G8.54: Windows' two bytes on power, whether outside power is on and what the battery is; None where not read."""
        import ctypes
        buf = (ctypes.c_ubyte * 12)()
        return (buf[0], buf[1]) if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(buf)) else None

    def company_value(self, hive: str) -> tuple[str | None, str | None]:
        """R375: (text, why it could not be read) of the settings for Claude Code that a company keeps in the Windows
        registry, for every program alike (the 64-bit part); one that is not there is (None, None). Reads only."""
        import winreg
        try:
            with winreg.OpenKey({"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}[hive],
                                r"SOFTWARE\Policies\ClaudeCode", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                v = winreg.QueryValueEx(k, "Settings")[0]
        except FileNotFoundError:
            return None, None
        except OSError as e:
            return None, e.strerror or type(e).__name__
        return (v, None) if isinstance(v, str) else (None, "it is not a text")

    def for_jobs(self, name: str) -> tuple[str | None, str]:
        """G8.87: where a job on Windows finds a program, or None; and why where that was not read. The runner's account is not
        the person's: it has the PATH Windows keeps for every account, and none of what the person added for themselves."""
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment") as k:
                path = str(winreg.QueryValueEx(k, "Path")[0])
                known = {}
                for v in {v.lower() for v in re.findall(r"%([^%;]+)%", path)} - {"path"}:
                    try:
                        known[v] = str(winreg.QueryValueEx(k, v)[0])
                    except FileNotFoundError:
                        pass  # not one Windows keeps for every account
        except OSError as e:
            return None, f"Windows' PATH for every account could not be read: {e.strerror or e}"
        return whole_path(name, [], path_for_jobs(path, known, os.environ), there=os.path.isfile), ""

    def git_off_path(self) -> str:
        """G8.87: the folder of git.exe where Git for Windows is installed for every account, asked where the PATH of every
        account has no git: its installer may leave that PATH alone, and an entry can be lost later. "" where there is none,
        where it lies in a person's own folder, or where Windows' note of it was not read: then nothing is said of it."""
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\GitForWindows") as k:
                folder = ntpath.join(str(winreg.QueryValueEx(k, "InstallPath")[0]), "cmd")
        except OSError:
            return ""
        return ntpath.dirname(whole_path("git", [], path_for_jobs(folder, {}, os.environ), there=os.path.isfile) or "")

    def windows_now(self) -> tuple[dict, dict]:
        """G8.58: what look reads of a Windows computer, and why for each part that was not read. Through Windows' own calls and its
        registry, which any account may read: a PowerShell question for the same is refused over ssh to an account with no
        administrator rights, after about 5 seconds each (seen 2026-12-13 on Windows 10 and 11). Nothing is written or sent."""
        import ctypes
        import winreg
        dll = {n: ctypes.WinDLL(n) for n in ("kernel32", "powrprof", "iphlpapi")}
        got, why = {}, {}

        def system():
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
                v = {n: str(winreg.QueryValueEx(k, n)[0]) for n in ("ProductName", "CurrentBuild")}
            # Windows 11 still calls itself Windows 10 there (seen); its builds begin at 22000
            name = v["ProductName"].replace("Windows 10", "Windows 11") if int(v["CurrentBuild"]) >= 22000 else v["ProductName"]
            return f"{name} (build {v['CurrentBuild']})"

        def memory():
            b = (ctypes.c_ulonglong * 8)(64)  # its size and the share in use, then bytes: in all, free, and what is not read here
            if not dll["kernel32"].GlobalMemoryStatusEx(ctypes.byref(b)):
                raise OSError("no answer")
            return b[1], b[2]

        def lid():
            b = (ctypes.c_ubyte * 128)()
            if not dll["powrprof"].GetPwrCapabilities(ctypes.byref(b)):
                raise OSError("no answer")
            return bool(b[2])

        def network():  # the kind of the adapter this computer's way out goes through, from its own table: nothing is sent
            n, row = ctypes.c_ulong(), (ctypes.c_ulong * 215)()
            rc = dll["iphlpapi"].GetBestInterface(ctypes.c_ulong(0x01010101), ctypes.byref(n))
            row[128] = n.value
            rc = rc or dll["iphlpapi"].GetIfEntry(ctypes.byref(row))
            if rc:
                raise OSError(f"code {rc}")
            return int(row[129])

        def programs():
            class Entry(ctypes.Structure):
                _fields_ = [("size", ctypes.c_ulong), ("_a", ctypes.c_ulong), ("pid", ctypes.c_ulong), ("_b", ctypes.c_size_t),
                            ("_c", ctypes.c_ulong * 5), ("name", ctypes.c_wchar * 260)]
            k = dll["kernel32"]
            k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
            h, e, names = ctypes.c_void_p(k.CreateToolhelp32Snapshot(2, 0)), Entry(), {}
            e.size = ctypes.sizeof(Entry)
            more = k.Process32FirstW(h, ctypes.byref(e))
            while more:
                names[e.pid] = e.name.lower()
                more = k.Process32NextW(h, ctypes.byref(e))
            k.CloseHandle(h)
            return names

        def ports():
            names, found = programs(), set()
            for family, wide, at, port, pid in ((2, 6, 1, 2, 5), (23, 14, 0, 5, 13)):
                size, buf, rc = ctypes.c_ulong(0), None, 122
                for _ in range(5):  # 122: the list grew since it was measured
                    rc = dll["iphlpapi"].GetExtendedTcpTable(buf, ctypes.byref(size), 0, family, 3, 0)
                    if rc != 122:
                        break
                    buf = (ctypes.c_ulong * (size.value // 4 + 64))()
                    size = ctypes.c_ulong(ctypes.sizeof(buf))
                if rc or buf is None:
                    raise OSError(f"code {rc}")
                for i in range(buf[0]):
                    row = buf[1 + i * wide:1 + (i + 1) * wide]
                    here = bytes(ctypes.string_at(ctypes.byref(buf, 4 * (1 + i * wide + at)), 4 if family == 2 else 16))
                    if here[:1] == b"\x7f" and family == 2 or here in (bytes(15) + b"\x01",) or here[:13] == bytes(10) + b"\xff\xff\x7f":
                        continue  # this computer itself
                    found.add(((row[port] & 255) << 8 | row[port] >> 8 & 255, names.get(row[pid], "")))
            return sorted(found)

        def runners():
            out = []
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services") as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    out.append(winreg.EnumKey(k, i))
            return sorted(x for x in out if x.lower().startswith("actions.runner."))
        for read in (system, memory, lid, network, ports, runners):
            try:
                got[read.__name__] = read()
            except Exception as e:  # noqa: BLE001 -- each part answers for itself; what is not read is said so
                why[read.__name__] = f"{type(e).__name__}: {e}"
        return got, why

    def dev_of(self, path: str) -> tuple[int, int] | None:
        try:
            st = os.stat(path)
            return os.major(st.st_dev), os.minor(st.st_dev)
        except OSError:
            return None

    def realpath(self, path: str) -> str:
        return os.path.realpath(path)

    def fetch(self, url: str, timeout: int = 30) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": "windstorm-repo-minions/" + VERSION})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", errors="replace")

    def now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone.utc)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def slept_s(self) -> float | None:
        """R83: seconds this computer has been suspended since boot (boot time minus monotonic time, the clock the
        watch's timer counts by); None where it cannot be read."""
        if os.name == "nt":  # G8.55: the milliseconds since the start, less the time Windows counted awake
            import ctypes
            awake, k = ctypes.c_ulonglong(), ctypes.windll.kernel32
            k.GetTickCount64.restype = ctypes.c_ulonglong
            return max(0.0, k.GetTickCount64() / 1e3 - awake.value / 1e7) if k.QueryUnbiasedInterruptTime(ctypes.byref(awake)) else None
        try:
            return max(0.0, time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC))
        except (AttributeError, OSError):
            return None

    def started_at(self) -> dt.datetime | None:
        """G8.60: when this Windows started, from the milliseconds it counts since then; None where it cannot be read."""
        try:
            import ctypes
            k = ctypes.windll.kernel32
            k.GetTickCount64.restype = ctypes.c_ulonglong
            return self.now() - dt.timedelta(milliseconds=k.GetTickCount64())
        except (AttributeError, OSError):
            return None

    def awake_s(self) -> float | None:
        """R334: this computer's waking time since its start (CLOCK_MONOTONIC, the clock the watch's timer counts by):
        no setting of the clock moves it. None where it cannot be read."""
        try:
            return time.clock_gettime(time.CLOCK_MONOTONIC)
        except (AttributeError, OSError):
            return None

    def isatty(self) -> bool:
        return sys.stdin.isatty()

    def read_enter(self) -> bool:
        """G7.15: the person presses Enter in their own terminal. False only for no answer: the input ended, or it is
        closed or not there. R242: whatever bytes come before Enter, Enter is Enter (main() makes standard input
        forgiving before it is read), so an error of decoding is never taken for "no Enter"."""
        stdin = sys.stdin
        if stdin is None or stdin.closed:
            return False
        try:
            return stdin.readline() != ""
        except OSError:  # the terminal went away while it waited
            return False

    def sudo_validate(self) -> int:
        """`sudo -v` attached to the person's terminal: sudo itself asks for the password (the person's step)."""
        try:
            return subprocess.run(["sudo", "-v"]).returncode
        except (OSError, subprocess.SubprocessError):
            return 1

    def mode_of(self, path: str) -> int | None:
        try:
            return os.stat(path).st_mode & 0o777
        except OSError:
            return None


# ----------------------------------------------------------------------------------------------------------- GitHub

class GitHubError(Exception):
    def __init__(self, status: int, data):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.data = data


class GitHub:
    """Every GitHub call. Runs `gh api` with the person's own login; a body goes on standard input, never argv.

    With MINIONS_RECORD=<file> each call and its answer is appended to that file as one JSON line (how the test
    stand-in's fixtures are recorded). GitHub puts short-lived tokens inside its own answers; record_answer blanks them."""

    def __init__(self, host: Host):
        self.host = host
        self.why = ""  # G5.15: why the last call got no HTTP answer, in words
        self.unread = False  # R353: the last call's answer came, said it went well, and could not be read
        self.limited_until: dt.datetime | None = None  # G8.14: GitHub's API limit for this login, spent until then

    def limited(self) -> bool:
        until = getattr(self, "limited_until", None)
        host = getattr(self, "host", None)
        now = host.now() if host is not None else dt.datetime.now(dt.timezone.utc)
        return until is not None and now < until

    def login_gate(self) -> str:
        """R160 (owner's ruling 11-24): an answer GitHub gives to a call sent without a login is never read as
        anything (a private repository answers 404 to it). Read once per command, before the first call: "" when
        the tool's gh has a login it can read, else why not, and no call is sent."""
        host = getattr(self, "host", None)
        if host is None:
            return ""
        if getattr(self, "_gate", None) is None:
            kept, why = login_kept(host)
            self._gate = "" if kept == "yes" else why
        return self._gate

    def api(self, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
        """GitHub's status and the answer read, or 0 with why (`why`) when there is no answer to lean on: none came,
        or (R353) one that says the call went well and cannot be read. That one is never given as an empty answer."""
        self.unread = False
        gate = self.login_gate()
        if gate:
            self.why = gate
            return 0, {"message": gate}
        if self.limited():  # G8.14: no call while the limit is spent; each one would only be refused
            self.why = limit_words(self.limited_until)
            return 429, {"message": self.why}
        # R144: github.com, as the login gh saved, whatever the shell exports (GH_HOST, GH_TOKEN, ...)
        # R354: a name in the path (an environment's, a branch's) as its UTF-8 bytes, each with a percent sign
        sent = re.sub(r"[^\x00-\x7f]+", lambda m: "".join(f"%{b:02X}" for b in m[0].encode("utf-8", "surrogateescape")), path)
        argv = ["gh", "api", "-i", "-X", method, sent, "-H", "Accept: application/vnd.github+json",
                "--hostname", "github.com"]
        stdin = None
        if body is not None:
            argv += ["--input", "-"]
            stdin = json.dumps(body)
        env = (self.host.gh_env() if getattr(self, "host", None) is not None
               else gh_environ(os.environ, gh_config_dir(os.environ, os.path.expanduser("~"))))
        self.late = 0  # R261: this call's own answer, whatever an earlier call got
        try:
            # R354: GitHub writes UTF-8, whatever this computer's own character set is
            p = subprocess.run(program(argv), input=stdin, capture_output=True, encoding="utf-8", errors="surrogateescape",
                               timeout=60, env=env, **no_window())
            raw = p.stdout
        except subprocess.TimeoutExpired:  # R261: gh gave no answer in time: said as that, never as could not be run
            self.late = 60
            RAN_OUT.append(60)  # R264: counted with this run's late calls, so no stop says running it again changes nothing
            self.why = (f"{LATE}: a GitHub call (gh api {method} {path}) gave no answer within 60 seconds"
                        + ("; it only reads, so nothing was changed by it" if method == "GET" else
                           ", so whether GitHub did it was not read"))
            return 0, {"message": self.why}
        except OSError as e:  # R261: not found, or found with this PATH and not started: apart
            found = not_started(e, argv, env).found
            self.why = (f"the GitHub CLI (gh) was found with this PATH ({found}) but could not be started: {e}" if found
                        else "the GitHub CLI (gh) could not be found with this PATH: " + (env.get("PATH") or "(none)"))
            return 0, {"message": self.why}
        except subprocess.SubprocessError as e:
            self.why = f"the GitHub CLI could not be run: {e}"
            return 0, {"message": self.why}
        status, data = parse_include(raw)
        self.why = "" if status else gave_none(hidden(tail(p.stderr or "", 2)))
        until = rate_limited_until(raw, status, data, self.host.now())
        if until is not None:
            self.limited_until = until
            self.why = limit_words(until)
        rec = os.environ.get("MINIONS_RECORD")
        if rec:
            kept = data
            if isinstance(data, Unread) and status < 300:  # R353: text not read may hold a token, so it is not kept
                kept = {"text": "(not read, so not kept)"}
            record_answer(rec, {"method": method, "path": path, "body": body, "status": status, "data": kept})
        spoiled = unread_answer(method, path, status, data, p.returncode)
        if spoiled:
            self.unread = True
            self.why = (f"GitHub answered HTTP {status} to a call (gh api {method} {path}), and the answer could not be "
                        f"read: {spoiled}" + ("; it only reads, so nothing was changed by it" if method == "GET" else
                                              ", so GitHub may have done what the call asked"))
            return 0, {"message": self.why}
        return status, data

    def get(self, path: str):
        status, data = self.api("GET", path)
        if status != 200:
            raise GitHubError(status, data)
        return data


TOKEN_REMOVED = "RECORDED-TOKEN-REMOVED"


def without_tokens(x):
    """R347: an answer of GitHub's without the tokens GitHub puts in it: every field named token or ending in _token (a
    registration or removal token, a private repository's temp_clone_token), and a token in a link (a private file's
    download_url). A field with nothing in it stays as it is."""
    if isinstance(x, dict):
        return {k: TOKEN_REMOVED if v and isinstance(v, str) and re.fullmatch(r"(\w*_)?token", str(k), re.I)
                else without_tokens(v) for k, v in x.items()}
    if isinstance(x, list):
        return [without_tokens(v) for v in x]
    return re.sub(r"(?i)([?&]token=)[^&\"\\\s]+", r"\1" + TOKEN_REMOVED, x) if isinstance(x, str) else x


def record_answer(path: str, row: dict) -> None:
    """R347: one JSON line in MINIONS_RECORD's file, without_tokens, the file for its owner only."""
    with open(path, "a", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        if os.name == "posix" and stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            os.chmod(path, 0o600)  # a file that was there already, wider
        f.write(json.dumps(without_tokens(row)) + "\n")


WATCH_CALLS_PER_HOUR = 28  # G8.14: one pass reads the repository and its runners (2 calls), every 5 minutes, and R361 2 more each half hour


def rate_limited_until(raw: str, status: int, data: object, now: dt.datetime) -> dt.datetime | None:
    """G8.14: when GitHub refused for its API limit (HTTP 403 or 429 with no calls left, or its words say so), the
    time it comes back, from GitHub's own headers; None for any other answer."""
    if status not in (403, 429):
        return None
    head = re.split(r"\r?\n\r?\n", raw or "", maxsplit=1)[0]
    left = re.search(r"(?im)^x-ratelimit-remaining:\s*(\d+)", head)
    words = str((data or {}).get("message", "")) if isinstance(data, dict) else ""
    reset = re.search(r"(?im)^x-ratelimit-reset:\s*(\d+)", head)
    retry = re.search(r"(?im)^retry-after:\s*(\d+)", head)  # GitHub's secondary limit says only this
    if not ((left and left.group(1) == "0") or "rate limit" in words.lower() or retry):
        return None
    if retry:
        return now + dt.timedelta(seconds=int(retry.group(1)))
    if reset:
        return dt.datetime.fromtimestamp(int(reset.group(1)), dt.timezone.utc)
    return now + dt.timedelta(seconds=60)


def limit_words(until: dt.datetime) -> str:
    return (f"GitHub's API limit for this login is spent until {until.strftime('%H:%MZ')}, and it comes back by itself "
            "then. Every program logged in as this account shares that limit; this tool's watch uses about "
            f"{WATCH_CALLS_PER_HOUR} calls an hour of it, and a few more for each job that ends here")  # R370: up to 3, counted in the README


class Unread(dict):
    """R353: an answer's text that is not JSON (cut off on its way, or another page in its place), never its meaning."""


def unread_answer(method: str, path: str, status: int, data: object, rc: int) -> str:
    """R353 (seen 2026-12-20: a list of runners cut in its middle was read as an empty one, and uninstall ended with the
    runner still on GitHub): why an answer that says the call went well is not read, or "" for an answer. GitHub's
    refusals keep their own status. An answer with no text is one only where GitHub gives none by its nature: a
    delete, a 202, 204 or 205 (a cancel, a switch), and a job asked to run again."""
    if not 200 <= status < 300:
        return ""
    if rc != 0:
        return f"the GitHub CLI (gh) gave it and ended with an error (exit {rc})"
    if isinstance(data, Unread):
        return "its text was cut off, or is not what GitHub sends"
    if data is None and method != "DELETE" and status not in (202, 204, 205) and not path.endswith("/rerun"):
        return "it holds no text, where GitHub sends some"
    return ""


def parse_include(raw: str) -> tuple[int, object]:
    """Split `gh api -i` output into the HTTP status and the JSON body (None when empty, Unread when not JSON)."""
    status = 0
    m = re.match(r"HTTP/[0-9.]+ (\d{3})", raw)
    if m:
        status = int(m.group(1))
    parts = re.split(r"\r?\n\r?\n", raw, maxsplit=1)
    body = parts[1] if len(parts) == 2 else ""
    body = body.strip(BLANKS)
    if not body:
        return status, None
    try:
        return status, json.loads(body)
    except ValueError:
        return status, Unread(text=body[:500])


# --------------------------------------------------------------------------------------------------- G1.10, G1.11

# Rule 7 (11-23), G8.16: a command printed for the person has been run exactly as printed on that kind of system
# (PRINTED_COMMANDS says where). Elsewhere the line says what is missing, what that means, and where to read.
INSTALL_GH = {
    "debian": "sudo apt update && sudo apt install gh",  # P1a: a fresh cloud image has no package lists yet
}
GH_DOCS = "https://github.com/cli/cli#installation"
# G8.16, the owner's ruling (11-23): `gh auth refresh -s workflow` acts only on a login made in a browser, so it was
# never run as printed here; the line says what is missing and names GitHub's own manual page for adding a permission.
GH_SCOPE_DOCS = "https://cli.github.com/manual/gh_auth_refresh"
# G8.16 (R108): every system command this tool prints for the person, with where it was run exactly as printed (its
# prompts answered by hand). Empty: not yet run as printed; its version is refused (test_strand) until it is, or the
# line is replaced by what is missing and where to read. Our own subcommands are run by the tests themselves.
PRINTED_COMMANDS = {
    "sudo apt update && sudo apt install gh":
        "2026-11-23, stock Ubuntu 22.04.5 (gh 2.4.0), Debian 12 (gh 2.23.0) and Ubuntu 24.04.5 (gh 2.45.0) virtual "
        "machines, typed as printed by the person, sudo's password typed at its own prompt",
    "gh auth login":
        "2026-11-23, the same three stock virtual machines: run as printed up to GitHub's one-time code, gh's own "
        "questions answered with their first choice; the login itself is the person's own act and was not done",
    "gh auth login --insecure-storage":  # R160
        "2026-11-24, a stock Ubuntu 24.04.5 virtual machine (gh 2.45.0, whose own help names the flag): run as "
        "printed up to GitHub's one-time code, gh's own questions answered with their first choice; the login itself "
        "is the person's own act and was not done",
    "GH_CONFIG_DIR={} {}": "",  # R397, the login line of a folder that a terminal of the person's own does not read
    "$was=$env:GH_CONFIG_DIR; $env:GH_CONFIG_DIR={}; {}; $env:GH_CONFIG_DIR=$was":  # the same in PowerShell
        "2026-12-23, a Windows 11 laptop, a standard account, over ssh, a stand-in for gh that says which folder it was given: "
        "typed as printed in PowerShell 5.1, the folder's name with a blank and an apostrophe: gh got that folder, and after "
        "the line the window's own GH_CONFIG_DIR was as before, once none and once one of its own",
    "sudo -v": "2026-11-23, a stock Ubuntu 24.04.5 virtual machine, as printed, the password typed at sudo's prompt",
    "journalctl -u {}.service": "2026-11-23, a stock Ubuntu 24.04.5 virtual machine, as printed, as the person",
    "sudo systemctl start {}.timer":
        "2026-11-23, a stock Ubuntu 24.04.5 virtual machine, steered (the watch's timer stopped by hand): as printed "
        "by status once the watch was silent 15 minutes; the timer active again",
    "chmod 750 {}":
        "2026-11-23, a stock Debian 12 virtual machine: copied from setup's own line (chmod 750 /home/debian) and run "
        "as printed; setup again then went through",
    "sudo chmod 750 /home/{}":
        "2026-11-23, a stock Ubuntu 24.04.5 virtual machine, steered (the runner's home opened to 755 by hand): copied "
        "from doctor's line and run as printed; doctor then read it kept",
    "sudo -u {} chmod 600 {}":
        "2026-11-24, a stock Ubuntu 24.04.5 virtual machine, steered (one credential file made 644 by hand, as the "
        "runner user): doctor's line with the three files, run as printed; doctor then read every promise kept",
    "sudo gpasswd -d {} {}":
        "2026-11-23, a stock Ubuntu 24.04.5 virtual machine, steered (the runner user put in a group by hand): "
        "doctor's line run as printed; doctor then read it kept",
    # R167 (2026-11-24): rehearsed on a stock machine (vm/run60), typed by hand as
    # printed, with links planted inside the home pointing at canaries outside, every canary read untouched after
    "sudo rm -rf --one-file-system /home/{}":
        "2026-11-24, a stock Ubuntu 24.04.5 virtual machine (coreutils 9.4): the runner user made as setup makes it, "
        "links planted inside its home by that user (to a canary folder, to a canary file, to /), the user removed "
        "with userdel and its home kept; the line typed by hand as printed, the password at sudo's prompt: "
        "exit 0, the home gone, every canary read the same before and after. With a disk mounted inside, it skipped "
        "that disk (exit 1), so the line names a mount first",
    # R206 (2026-11-26): setup's step for a runner .env that could not be read; filled from the stock-machine run
    "sudo chown -h {} {} && sudo -u {} chmod u+rw {}":
        "2026-11-26, a stock Ubuntu 24.04.5 virtual machine (coreutils 9.4), steered (the runner user and its folder "
        "made as setup makes them, a .env planted): setup's own .env reader printed the stop, and its line was typed "
        "by hand as printed, the password at sudo's prompt, for a .env of root's at 600 and one of the runner user's "
        "at 000: exit 0, the file the runner user's at 600, its bytes the same by sha256, read as the runner user",
    "sudo -u {} mv -n -T -- {} {}":
        "2026-11-26, the same machine and steering: setup's own .env reader printed the stop and its line was typed "
        "by hand as printed, for a .env that is a link the runner user made (to /etc/hostname) and one that is a "
        "folder of root's: exit 0, .env no longer there, the link or folder kept whole under the dated name printed, "
        "the link's target the same by sha256",
    "mv -n -T -- {} {}":  # R208: the lock file's path set aside
        "2026-11-26, a stock Ubuntu 24.04.5 virtual machine (coreutils 9.4), steered (a folder planted at the lock's "
        "path in a home whose path holds a space): status printed the stop and its line was typed by hand as "
        "printed: exit 0, the folder kept whole under the dated name, and status then went past the lock. With the "
        "printed name made to exist first, mv said it was not replacing it and ended 1, nothing moved; the next "
        "stop printed a name still free, and that line as printed ended 0, the made file untouched. The same, on a "
        "stock Ubuntu 22.04.5 virtual machine (coreutils 8.32): mv ended 0 in silence and moved nothing, the next "
        "stop's line as printed ended 0",
    "ren {} {}":  # the same step on Windows
        "2026-12-13, a Windows 11 laptop, a standard account, steered (a folder planted at the lock's path in a home whose "
        "path holds a space): the tool's stop printed the line, and it was run as printed from a script file, not typed, "
        "in PowerShell 5.1 and in cmd: exit 0 in both, the folder kept whole under the dated name; with that name made to "
        "exist first, nothing was moved, over it or into it",
    "Rename-Item -LiteralPath {} -NewName {}":
        "2026-12-13, the same laptop and steering, the home's path holding [1] and $x: run as printed from a script file in "
        "PowerShell 5.1: exit 0, the folder kept under the dated name; cmd has no such command, and the sentence says "
        "(in PowerShell)",
    "sudo userdel {}":  # R301, R309: a runner user this tool only knows as begun; its home is left, never with -r
        "2026-12-13, a stock Ubuntu 24.04.5 virtual machine, steered (a user of that name made by hand, another disk and two "
        "folders of the same disk mounted in its home): typed as printed, the password not asked (a sudo rule of the "
        "rehearsal's): exit 0, the user gone, the home and every file in it and in the three mounts still there",
    "sudo umount {}":  # R309
        "2026-12-13, the same machine and steering, also a name with a blank: each line typed as uninstall and the kept "
        "home's step printed them, the last made first: exit 0 each, nothing mounted there afterwards, every file in the "
        "disk and in the folders read the same",
    "sudo mv -n -T -- {} {}":  # R307: a job hook that this tool did not write, set aside by name
        "2026-12-13, the same machine, steered (a job hook of another text put there by hand): setup's own reader of the "
        "hooks printed the stop and its line was typed as printed: exit 0, the file kept whole under the dated name "
        "printed; the same step of setup then wrote this version's two hooks",
    "sudo kill {}":
        "2026-11-23, a stock Ubuntu 24.04.5 virtual machine, steered (the runner's unit blanked in the state and its "
        "service file moved aside by hand): uninstall's line with the one PID, run as printed; no process of it left",
    # G7.15 (R112): the command the person runs in their own terminal, which shows their lines and waits for Enter.
    "python3 -I {} setup {}{}":
        "2026-11-23, a stock Ubuntu 24.04.5 virtual machine: printed by setup in the agent's shell, passed on by the agent "
        "and run as printed by the person in their own terminal; its 11 lines shown, Enter pressed, the password typed at "
        "sudo's prompt, and setup went to the end",
    "python3 -I {} uninstall {}{}":
        "2026-11-23, the same machine: printed by uninstall in the agent's shell (as uninstall --all), run as printed in "
        "the person's own terminal; its 3 lines shown, Enter pressed, the password typed at sudo's prompt, and uninstall "
        "went to the end",
    "python3 -I {} uninstall --all":
        "2026-11-23, a stock Ubuntu 24.04.5 virtual machine: status, run from the tool's copy with the skill's folder "
        "deleted, printed it; run as printed, uninstall went to the end",
}


def os_release_id(host: Host) -> str:
    text = host.read("/etc/os-release") or ""
    ids = []
    for line in lines_of(text):
        if line.startswith(("ID=", "ID_LIKE=")):
            ids += words_of(line.split("=", 1)[1].strip(BLANKS).strip('"'))
    for i in ids:
        if i in ("debian", "ubuntu"):
            return "debian"
        if i in ("fedora", "rhel", "centos"):
            return "fedora"
        if i == "arch":
            return "arch"
    return ""


# R77: said in the line itself, where an agent told that gh is missing looks for another road to GitHub.
GH_ONLY = ("This skill reaches GitHub only through the GitHub CLI and its own login: no SSH key and no other saved "
           "login on this computer is used or looked for. This step is yours, in your own terminal")


def check_github_cli(host: Host, rep: Report, repo: str | None = None) -> bool:
    """G1.10: the first check. Without the GitHub CLI and a login, nothing else runs."""
    if not host.which("gh"):
        key = os_release_id(host) if host.system() == "Linux" else host.system()
        cmd = INSTALL_GH.get(key)
        rep.need((f"install the GitHub CLI: {C0}{cmd}{C1}. " if cmd else
                  "install the GitHub CLI: it is not installed here, and without it nothing of this skill runs. This "
                  f"tool has seen no install command run on this kind of system, so it names none: read {GH_DOCS}. ")
                 + GH_ONLY)
        return False
    return check_gh_road(host, rep, repo)


SPENT = "GitHub's API limit for this login is spent"  # R374: login_read's words for a refusal for the limit


def login_read(host: Host) -> tuple[str, str | None, str]:
    """G1.18 (R146, family rule 6: AN EXIT CODE CAN SAY "NO" FOR "COULD NOT ASK"): whether gh's saved login for
    github.com works, in three answers, from one `gh api -i user`. `gh auth status` cannot tell them apart: seen on
    Ubuntu's own gh 2.45.0, a saved login with GitHub unreachable gave exit 0 and "Failed to log in"; seen on gh
    2.105.0, it gave exit 1, the same exit as no saved login at all.
    ("yes", the account's name or None, "") when GitHub answered 200;
    ("no", None, why) when GitHub refused the login (401) or gh said it has none (exit 4 and no HTTP status line);
    ("unread", None, gh's last lines) for anything else: no answer from GitHub, a timeout, another status."""
    rc, out = host.run(["gh", "api", "-i", "user", "--hostname", "github.com"], timeout=60)
    status, data = parse_include(out)
    if status == 200:
        name = data.get("login") if isinstance(data, dict) else None
        return "yes", name if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9-]+", name) else None, ""
    if status == 401:
        return "no", None, "GitHub refuses the login gh saved for github.com (HTTP 401)"
    if until := rate_limited_until(out, status, data, host.now()):  # R374: GitHub refuses this first question too
        return "unread", None, f"{SPENT} until {until.strftime('%H:%MZ')}"
    if not status and rc == 4:
        return "no", None, "gh has no saved login for github.com"
    own = data.get("message") if status and isinstance(data, dict) else None
    if isinstance(own, str) and own.strip(BLANKS):  # R374: GitHub's own words alone, not its answer's headers
        return "unread", None, f"HTTP {status}: {hidden(own.strip(BLANKS).rstrip('.'))[:300]}"
    # gh's own lines about logging in, out or refreshing are not passed on: this answer is "could not ask", not "no"
    said_ = [x.strip(BLANKS) for x in lines_of(said(out))  # R168: words shown, gh's standard error too
             if x.strip(BLANKS) and not re.search(r"gh auth|log ?in|log ?out|refresh", x, re.I)]
    own = hidden(" / ".join(said_[-2:]))
    if not status and rc != 127:  # R377: gh ran and no HTTP answer came: the words of every later call (127: gh was not
        return "unread", None, gave_none(own)  # started or ran out of time, and its reason has its own words)
    return "unread", None, (f"HTTP {status}: " if status else "") + (own or f"gh exit {rc}, no words")


NO_LOGIN = "could not read your GitHub login"


def login_refused(why: str) -> bool:
    """R276: the watch's one reading of whether a reason is a refused or missing login: gh's own words for none, or
    GitHub's refusal, which this tool always says as "HTTP 401" (in parentheses, or "GitHub answered HTTP 401"); never
    a bare 401, which a path in the reason (gh's folder, a user's name) can hold."""
    return NO_LOGIN in why or "auth login" in why or "HTTP 401" in why
LATE = "gh did not answer in time"  # R254: login_kept's words for a call that ran out of the tool's time limit


def late_step(cmd: str = "run the same command again") -> str:
    """R254: the next step after a gh call that ran out of time. gh 2.106 and later may ask GitHub to renew a login
    that expires while `gh auth token` runs, and may wait for another gh that holds its settings (its own source,
    pkg/cmd/auth/token and internal/config at v2.106.1); a busy computer can hold any call."""
    return (f"{cmd}; if this same line comes back, check that this computer reaches GitHub "
            "(https://www.githubstatus.com says whether GitHub is up) and that no other gh command on it is stuck, "
            f"first; then {cmd}. If this computer slept or its network was slow while it ran, running it again once "
            "it is awake is enough")  # R261


TOKEN_SHAPE = re.compile(r"gh[opsur]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+")


def hidden(words: str) -> str:
    """R377: gh's own words before they are shown or kept: no token, and no name or password of a proxy's address."""
    return re.sub(r"(://)[^/@\s]+@", r"\1***@", TOKEN_SHAPE.sub("***", words))


def login_kept(host: Host) -> tuple[str, str]:
    """R160 (rule 11, rule 6): whether the tool's own gh, run as the watch runs when nobody is logged in (no session
    bus: NO_BUS), has a login for github.com. Three answers, from `gh auth token`: ("yes", "") a token came back;
    ("no", why) gh says it has none; ("unread", why) anything else. The token is never kept, printed or copied: only
    whether one line came back is read. gh older than 2.17 has no `auth token` and keeps a login only in its file or
    the shell (a keyring came in 2.26), so there its file is read for whether a token line is there.
    R204 (seen 2026-11-26, a stock Ubuntu 22.04 with the distribution's gh 2.4.0): such a gh is known only by the
    answer seen from it to this very call: exit 1, nothing on standard output, and `unknown flag: --hostname` as one
    whole line on standard error (any line of it, so a warning line before or after it changes nothing); any other
    answer is could not be read, never the older road. This call's standard output is a token when it works, so
    nothing of it is ever printed or logged, whatever the exit: a stop says only its length, and the first two lines
    gh wrote on standard error, each quoted as read."""
    rc, out = host.run(["gh", "auth", "token", "--hostname", "github.com"])
    got = [x.strip(BLANKS) for x in lines_of(out) if x.strip(BLANKS)]
    if rc == 0 and len(got) == 1 and re.fullmatch(r"[^ \t]+", got[0]):
        return "yes", ""
    if re.search(r"no oauth token found", said(out), re.I):  # R168: gh's refusal words are on its standard error
        return "no", (f"{NO_LOGIN}: gh has none for github.com that it can read when nobody is logged in (a login "
                      "kept only in a keyring, or only in a shell's GH_TOKEN, cannot be read then)")
    err = [x.strip(BLANKS) for x in lines_of(getattr(out, "err", "")) if x.strip(BLANKS)]
    # R204: gh 2.4.0's answer, as seen: exit 1, nothing on standard output, the phrase as one whole line on standard
    # error (any line: a warning line beside it changes nothing)
    if rc == 1 and str(out) == "" and any(re.fullmatch(r"unknown flag: --hostname", head) for head in err):
        return hosts_file_login(host)
    first = [x for x in err if not TOKEN_SHAPE.search(x)][:2]
    n = getattr(out, "timed_out", 0)
    if n:  # R254: gh started and gave no answer in the time allowed; never said as a gh that is not there
        return "unread", (f"{LATE}: asked whether it has a login for github.com (gh auth token), it gave no answer "
                          f"within {n} second{'' if n == 1 else 's'}, so its login could not be read")
    found = getattr(out, "found", "")
    if rc == 127 and found:  # R261: PATH holds gh, and it could not be started: never said as not found
        return "unread", (f"the GitHub CLI (gh) was found with this PATH ({found}) but could not be started, so it "
                          "could not be asked for its login" + (f": {as_read(first[0])}" if first else ""))
    if rc == 127:  # Host.run: gh not found with this PATH: the words are Python's, not gh's
        return "unread", ("the GitHub CLI (gh) could not be found with this PATH, so it could not be asked "
                          "for its login" + (f": {as_read(first[0])}" if first else ""))
    heard = (("on standard error " + ", then ".join(as_read(x) for x in first)) if first else
             "no words on standard error") + f"; its standard output, {len(str(out))} character(s), is not shown"
    return "unread", f"gh could not be asked whether it has a login for github.com: gh exit {rc}, {heard}"


NO_FILE = " is not there, so gh has no login saved here yet"  # R204: read, not guessed (hosts_file_login)


def hosts_file_login(host: Host) -> tuple[str, str]:
    """R160: for a gh with no `auth token`: is a token line under github.com in gh's own file? Only whether one is
    there is read; its value is never kept. R204: a file that is not there is no login (gh 2.4.0, seen 2026-11-26 on
    a stock Ubuntu 22.04, leaves no folder of its own at all before its first login); a file there that cannot be
    opened, or a folder on its path that cannot be read, is could not be read."""
    path = os.path.join(host.gh_env().get("GH_CONFIG_DIR") or gh_config_dir(host.environ(), host.home()), "hosts.yml")
    text, why = host.read_checked(path)
    if text is None and why is None:
        return "no", f"{NO_LOGIN}: {path}{NO_FILE}"
    if text is None:
        return "unread", (f"gh could not be asked whether it has a login for github.com, and {path} could not be "
                          f"read: {as_read(why)}")
    here = False
    for line in lines_of(text):
        if line and not line[0].isspace():
            here = line.split(":", 1)[0].strip(BLANKS).strip("'\"") == "github.com"
        elif here and re.match(r"\s+oauth_token:\s*\S", line):
            return "yes", ""
    return "no", f"{NO_LOGIN}: {path} holds no login for github.com"


# login_where's words where gh named a place, or was not read (R267): never "none is saved" beside them
LOGIN_READ = ("gh keeps", "gh reads", "where gh keeps one was not read")


def login_where(host: Host) -> tuple[str, str]:
    """R160: where gh keeps the person's login, from gh's own word in `gh auth status` run in the person's own
    environment (run_own), and the scopes it names. Words only; nothing of it is acted on."""
    rc, out = host.run_own(["gh", "auth", "status", "--hostname", "github.com"])
    if late(out):  # R267: gh named nothing; it is not said to name no place
        return f"where gh keeps one was not read: {said(out)}", ""
    out = said(out)  # R168, on purpose: gh 2.4.0 and 2.23.0 print `auth status` on standard error, newer gh on output
    m = re.search(r"Token scopes:\s*(.+)", out)
    scopes = ", ".join(re.findall(r"'([^']+)'", m.group(1)) or [x.strip(BLANKS) for x in m.group(1).split(",") if x.strip(BLANKS)]) \
        if m else ""
    env = re.search(r"\((GH_TOKEN|GITHUB_TOKEN|GH_ENTERPRISE_TOKEN|GITHUB_ENTERPRISE_TOKEN)\)", out)
    if "(keyring)" in out:
        where = "gh keeps it in this computer's keyring, which only a logged-in session can open"
    elif env:
        where = f"gh reads it from your shell's {env.group(1)}, which the check every 5 minutes does not have"
    else:  # R204: true of a gh never logged in too; no phrase of gh's is matched for it
        where = "gh names no place where it keeps one here, and it may have none saved yet"
    return where, scopes


def moved_home(host: Host) -> tuple[str, str]:
    """Row R398: whether this run's home folder is the account's own, read as the same folder and never as the same text
    (a link, a short name, a drive letter and other case are ordinary homes): ("", "") it is, ("another", words that name
    both) or ("unread", words that say why). This tool's record lies in the home folder, and the watch and a terminal the
    person opens have the account's own."""
    here, (own, why) = host.home(), host.own_home()
    if here == own:
        return "", ""
    name = "USERPROFILE" if host.system() == "Windows" else "HOME"
    if own:
        try:
            if os.path.samefile(here, own):
                return "", ""
            return "another", f"{name} is set to {here} where this command runs, and this account's own home folder is {own}"
        except OSError as e:
            why = f"{e.filename or own}: {e.strerror or e}"
    return "unread", (f"whether {here}, the home folder where this command runs, is this account's own could not be read ({why}); if it is "
                      "not, neither the watch nor a terminal you open yourself finds what this tool records here")


def moved_home_stop(host: Host, rep: Report) -> bool:
    """Row R398, setup and move alone: True when it stopped, as this run's home folder is not the account's own."""
    answer, words = moved_home(host)
    if answer == "another":
        rep.stop(f"{words}: neither the watch nor a terminal you open yourself would find what this tool records here. {nothing_changed()}. "
                 f"Your next step: run the same command where {words.split(' ', 1)[0]} is {host.own_home()[0]}, as it is in a terminal you open yourself")
    elif answer:
        rep.warn(words)
    return answer == "another"


def other_record(host: Host) -> str:
    """Row R398: where this tool's record may stand when the one read here does not name what is there, with the one line
    that reads it there: this same step, where it takes --home, else status. "" where --home named the folder read here."""
    if host.home_at:
        return ""
    typed = getattr(host, "typed", "") or "status"
    answer, words = moved_home(host)
    if answer == "another":
        own = host.own_home()[0]
        return (f" {words}: this run read the record in {host.state_dir()}. What was set up from a terminal you opened yourself is recorded in "
                f"{os.path.join(own, '.minions')}, and {C0}{typed} --home {shell_word(own)}{C1} reads it there.")
    return ((f" {words[:1].upper()}{words[1:]}." if answer else "") + " If setup ran where the home folder was another one, as an agent's "
            f"shell or a container can have it, its record is there: {C0}{typed} --home {HOME_PLACEHOLDER}{C1}, with that home folder in place "
            f"of {HOME_PLACEHOLDER}, reads it.")


def home_named_stop(host: Host, folder: str) -> str:
    """Row R398: why --home FOLDER is not taken, "" where it is: a folder with a record of this tool that this account owns."""
    if folder == HOME_PLACEHOLDER:
        return f"{HOME_PLACEHOLDER} stands for the home folder that setup had: put that folder's path there"
    record = os.path.join(os.path.abspath(folder), ".minions")
    try:
        st = os.lstat(record)
    except (FileNotFoundError, NotADirectoryError):
        return f"there is no {record}, so no record of this tool is in the folder named with --home"
    except OSError as e:
        return f"{record} could not be read ({e.strerror or e})"
    if not stat.S_ISDIR(st.st_mode) or (os.name != "nt" and st.st_uid != host.uid()):
        return f"{record} is not a folder of this account's own, so it is not read as this tool's record"
    return ""


def login_command(host: Host, command: str) -> str:
    """Row R397: gh's login command, marked, for the folder this tool reads the login from. Where GH_CONFIG_DIR or
    XDG_CONFIG_HOME (or HOME, row R398) moved that folder in the shell this runs in, a terminal of the person's own may
    know neither: there the bare line logs in to another folder, and gh makes that account the active one of the person's everyday gh. So
    the line names the folder then, and stays bare where a terminal without the two reads the same one. PowerShell
    keeps a variable for the window, so there it is put back after the command."""
    env = host.environ()
    place = host.gh_env().get("GH_CONFIG_DIR") or gh_config_dir(env, host.home())
    usual = gh_config_dir({k: v for k, v in env.items() if k not in GH_PLACE_SETTINGS}, host.own_home()[0] or host.home())
    if os.path.normcase(os.path.normpath(place)) == os.path.normcase(os.path.normpath(usual)):
        return cmd(command)
    if os.name == "nt":
        return cmd(f"$was=$env:GH_CONFIG_DIR; $env:GH_CONFIG_DIR={ps_quote(os.path.abspath(place))}; {command}; $env:GH_CONFIG_DIR=$was")
    return cmd(f"GH_CONFIG_DIR={shlex.quote(os.path.abspath(place))} {command}")


def login_step(host: Host) -> str:
    """R160: the one login step that keeps the login in gh's own file, marked as a command (rule 31 B):
    `--insecure-storage` where this gh has that flag, read from gh's own help now; a gh without it has no keyring
    and keeps every login in that file already."""
    rc, out = host.run(["gh", "auth", "login", "--hostname", "github.com", "--help"])
    if late(out):  # R266: a help that gave no answer is not a gh without the flag; both steps are said, by which gh
        return (login_command(host, "gh auth login --insecure-storage") + " (" + late_words("gh, asked whether it has that flag "
                "(gh auth login --help),", out, "so which gh this is was not read") + "; where gh answers that it "
                "has no such flag, " + login_command(host, "gh auth login") + " keeps the login in its own file already)")
    out = said(out)  # R168, on purpose: the flag's name is looked for in gh's help, whichever stream it is on
    return login_command(host, "gh auth login --insecure-storage" if "--insecure-storage" in out else "gh auth login")


def none_saved(host: Host, hosts: str, where: str) -> str:
    """R255 (read in the code 2026-12-06): when gh, asked as the watch asks it, has no login for github.com, whether
    none is saved on this computer at all, said only from what was read: gh's own status in the person's shell names
    no place it keeps one (not the keyring, not a variable of the shell), none of the four token variables is in that
    shell, and gh's file is not there or names no github.com (a login kept in a keyring is named in that file too).
    Returns what was read, for the stop's words, or "" where a login may be there: then the stop says it could not be
    read, as before. A file that cannot be read is never none. No phrase of gh's is matched for it."""
    if where.startswith(LOGIN_READ):
        return ""
    env = host.environ()
    if any(env.get(n) for n in GH_NOT_HANDED if n != "GH_HOST"):
        return ""
    text, why = host.read_checked(hosts)
    if why is not None:
        return ""
    if text is None:
        return f"{hosts}{NO_FILE}"
    for line in lines_of(text):
        if line and not line[0].isspace() and line.split(":", 1)[0].strip(BLANKS).strip("'\"") == "github.com":
            return ""
    return f"{hosts} holds no login for github.com"


def keyring_step_words(host: Host, repo: str | None, rep: Report, why: str = "") -> None:
    """R160 (owner's ruling 11-24, option A): the stop, the one step, and the six things the person hears before
    choosing it (the git question's line added by the owner's ruling of 11-24, as seen on a desktop login). This tool
    made nothing on GitHub when this is said, and on this computer at most look's mark in its record (R274). R204: where
    login_kept read that gh's file is not there, the stop says that."""
    where, scopes = login_where(host)
    hosts = os.path.join(host.gh_env().get("GH_CONFIG_DIR") or gh_config_dir(host.environ(), host.home()), "hosts.yml")
    none = none_saved(host, hosts, where)
    if none:  # R255: no login is there, so none is said, never that one could not be read
        head = f"no GitHub login is saved on this computer for github.com: {none}, and no token for gh is in your shell"
    else:
        if why == f"{NO_LOGIN}: {hosts}{NO_FILE}" and not where.startswith(LOGIN_READ):
            where = f"{hosts}{NO_FILE}"  # the same path hosts_file_login read
        head = f"{NO_LOGIN} the way this computer's check every 5 minutes will read it, when nobody is logged in: {where}"
    again = f"{C0}look {repo}{C1}" if repo else "the same command"
    rep.stop(f"{head}. {made_nothing()} Your next step, in your own terminal, if "
             f"you choose it after the lines below: {login_step(host)}, then {again} again")
    rep.tell(f"What that step does: gh then keeps your GitHub login in {hosts}, as plain text, which your account and "
             "this computer's admins can read.")
    rep.tell("What that login can do: everything gh was allowed on your GitHub account"
             + (f" (its scopes: {scopes})" if scopes else "") + ", on every repository of yours, not only this one.")
    rep.tell("Where else it then is: in every copy or backup of your home folder, and on this computer's disk for "
             "whoever gets the disk, if the disk is not encrypted.")
    rep.tell("Why it is needed: the check every 5 minutes runs when nobody is logged in, and then only that file "
             "can be read.")
    rep.tell('If gh asks "Authenticate Git with your GitHub credentials?": this tool does not need it. Answered Yes '
             "(gh's first choice), gh also makes itself git's helper for github.com and gist.github.com, two settings "
             "in ~/.gitconfig, and git on this computer then uses this login too; answered No, gh leaves git as it is.")
    but = record_only()  # R274
    rep.tell("If you would rather not, stop here: this tool made nothing" + (f" on GitHub, and nothing here{but}" if but
             else "") + ", and this computer will not run jobs.")


def check_gh_road(host: Host, rep: Report, repo: str | None = None) -> bool:
    """G1.17 (R144, rule 2): the tool's gh goes to github.com as the login gh saved, the same for setup (run from the
    person's shell) and the watch (run without it). Names the account it acts as; what of the shell it found and does
    not use, and why; where the saved login is read, kept for the watch. No saved login for github.com: need you."""
    env = host.environ()
    found = [n for n in GH_NOT_HANDED if env.get(n)]
    place = gh_config_dir(env, host.home())
    moved = [n for n in GH_PLACE_SETTINGS if env.get(n)]
    host.gh_place = place  # R160: this run's gh reads it here; the record keeps it only after the reads below pass
    unused = (f" Found in your shell and not used by this tool: {', '.join(found)}. The watch runs without your "
              "shell, so this tool's every GitHub call, setup's and the watch's alike, goes to github.com as the login "
              "gh saved; your own use of gh is unchanged.") if found else ""
    kept, why = login_kept(host)  # R160: first, read as the watch reads it; nothing is asked of GitHub before it
    if kept == "no":
        keyring_step_words(host, repo, rep, why)
        return False
    if kept == "unread":
        rep.stop(f"{why}. {made_nothing()} "
                 + (f"Your next step: {late_step()}" if why.startswith(LATE) else settle_first()))  # R254
        return False
    answer, name, why = login_read(host)
    if answer == "no":
        rep.need(f"log in to GitHub: run {login_command(host, 'gh auth login')} and follow its steps ({why}). {GH_ONLY}{unused}")
        return False
    if answer == "unread" and why.startswith(SPENT):
        rep.stop(f"{why}, and it comes back by itself then. Every program logged in as this account shares that limit. "
                 f"Running it before then changes nothing. {nothing_changed()}. Your next step: wait until "
                 f"{why.rsplit(' ', 1)[1]} first; then run the same command again.{unused}")
        return False
    if answer == "unread":
        rep.stop(f"GitHub could not be asked whether gh's saved login for github.com works: {why}. "
                 f"{nothing_changed()}. {no_road()}.{unused}")
        return False
    # R160: kept only once every login read has passed, so a stop above has made nothing on this computer but look's
    # mark (R274); a stop after it says it kept this
    data = load_state(host)
    if (data.get("gh") or {}).get("config_dir") != place:
        data["gh"] = dict(data.get("gh") or {}, config_dir=place)
        try:
            save_state(host, data)
        except OSError as e:
            rep.stop(f"could not keep where gh saves its login ({place}) in {host.state_dir()}: {e}. The watch runs "
                     "without your shell and would read another place; nothing was changed. Settle what it says, then "
                     "run the same command again")
            return False
        _WROTE["place"] = host.state_dir()  # R274
    who = f"as {name}, the login gh saved for github.com" if name else \
        "as the login gh saved for github.com (its name could not be read from gh's answer)"
    where = (f", read from {place} (your shell's {' and '.join(moved)}; the watch reads it there too)"
             if moved else "")
    rep.ok(f"GitHub CLI installed and logged in: this tool acts {who}{where}")
    if found:
        rep.warn(unused.strip(BLANKS))
    return True


ADMIN_GROUPS = {"Linux": ("sudo", "admin", "wheel"), "Darwin": ("admin",)}


def admin_on_windows(host: Host, rep: Report) -> bool:
    """G8.58: is this account an administrator's, by the number of the group, also in a terminal without those rights, where Windows
    lists the group all the same. Setup itself reads the terminal's own rights."""
    rc, out = host.run(["whoami.exe", "/groups", "/fo", "csv", "/nh"])
    numbers = set(re.findall(r'"(S-1-[0-9-]+)"', str(out)))
    if rc != 0 or not numbers:
        rep.stop(f"whether this account is an administrator's could not be read ({code_words('whoami', rc, out, last_line(out)[:160])}). "
                 f"Nothing was touched{record_only()}. " + settle_first())
        return False
    if SID_ADMINS in numbers:
        rep.ok("you are an administrator of this computer; setup needs a terminal with those rights, once")
        return True
    rep.need("this needs an administrator of this computer: the runner's service and its account need those rights once: run it "
             "as an account that is an administrator, or ask this computer's administrator")
    rep.stop(f"not touched anything{record_only()}: this account is not an administrator's. Run it as one that is, or ask this "
             "computer's administrator")
    return False


def check_admin(host: Host, rep: Report) -> bool:
    """G1.11: the person can become admin on this computer, or `look` stops before anything is touched (but for what
    the stop names, R274)."""
    system = host.system()
    if system == "Windows":
        return admin_on_windows(host, rep)
    if host.uid() == 0:
        rep.ok("running as the computer's admin (root)")
        return True
    groups = set(host.groups())
    wanted = ADMIN_GROUPS.get(system, ())
    if groups.intersection(wanted):
        rep.ok(f"you can become admin on this computer (member of {', '.join(sorted(groups.intersection(wanted)))}); "
               "setup will ask for the admin password once")
        return True
    if system == "Linux" and host.which("sudo"):
        rc, said_ = host.run(["sudo", "-n", "true"])
        if rc == 0:
            rep.ok("you can become admin on this computer (sudo)")
            return True
        if late(said_):  # R266: never "cannot become admin" from a sudo that gave no answer
            rep.stop(late_words("sudo, asked whether this account can become admin (sudo -n true),", said_,
                                "so whether it can was not read: nothing was touched" + record_only()) + ". "
                     + settle_first())
            return False
    rep.need("this needs an admin of this computer: making the runner's own user and its boot service needs admin "
             "rights once: run it as an account that can become admin (a member of sudo), or ask this computer's admin")
    rep.stop(f"not touched anything{record_only()}: this account cannot become admin on this computer. Run it as an "
             "account that can, or ask this computer's admin")
    return False


# ------------------------------------------------------------------------------------------------- G1.1 to G1.3

def check_repository(gh: GitHub, host: Host, repo: str, rep: Report) -> dict | None:
    """G1.1 visibility, G1.2 account kind, G1.3 the rights the next steps need."""
    status, data = gh.api("GET", f"repos/{repo}")
    if status != 200 or not isinstance(data, dict):
        rep.stop(f"could not read {repo} on GitHub ({code_said(status, gh)}): " + github_next(status, repo, gh=gh))  # R230
        return None
    visibility = data.get("visibility") or ("private" if data.get("private") else "public")
    if visibility != "private":
        rep.stop(f"{repo} is {visibility}: Repo Minions never puts a runner on a repository that is not private, "
                 "because on a public one a stranger's pull request could run code on your computer")
        return None
    rep.ok(f"{repo} is private")
    kind = (data.get("owner") or {}).get("type")
    if kind == "Organization":
        rep.ok("organisation: this version gives this one repository its own runner on this computer; runner "
               "groups for an organisation's chosen repositories come in the next version")
    elif kind == "User":
        rep.ok("personal account: one runner per repository")
    else:
        rep.warn("could not read whether the owner is a person or an organisation")
    perms = data.get("permissions") or {}
    if perms.get("admin"):
        rep.ok("your login is admin on the repository (needed to register a runner)")
    else:
        rep.need("admin on the repository is needed to register a runner: ask its owner, or log in as one")
    scopes = token_scopes(host)
    if scopes is None:
        rep.warn("could not read the token's scopes; the workflow scope is needed to change workflow files")
    elif "workflow" in scopes:
        rep.ok("your login has the workflow scope (needed to change workflow files)")
    else:
        rep.need("your login may not change workflow files (it lacks GitHub's workflow permission), so a workflow "
                 "cannot be moved to your runner until it has it. Adding a permission to your login is your step, in "
                 f"your own terminal: read {GH_SCOPE_DOCS}, then run look again", blocks=False)
    return data


def lacks_workflow(host: Host) -> bool:
    """R246: the login's scopes are read and `workflow` is not among them (unread scopes are not a lack)."""
    scopes = token_scopes(host)
    return scopes is not None and "workflow" not in scopes


def token_scopes(host: Host) -> set[str] | None:
    """The scopes `gh auth status` shows for github.com; None when it shows none (for example a fine-grained token).
    Only the scope names are read from that output; nothing else of it is kept or shown."""
    rc, out = host.run(["gh", "auth", "status", "--hostname", "github.com"])
    if rc != 0:
        return None
    out = said(out)  # R168, on purpose: gh 2.4.0 and 2.23.0 print `auth status` on standard error, newer gh on output
    m = re.search(r"Token scopes:\s*(.+)", out)
    if not m:
        # R97: an older gh (2.4.0 on Ubuntu 22.04) prints no scopes; GitHub itself sends them with every answer to a
        # classic token, in the X-OAuth-Scopes header. Only that header's names are read; a token without it
        # (fine-grained) stays "could not read".
        rc, out = host.run(["gh", "api", "-i", "user", "--hostname", "github.com"])
        head = out.split("\r\n\r\n", 1)[0].split("\n\n", 1)[0] if rc == 0 else ""
        h = re.search(r"^X-Oauth-Scopes:[ \t]*(.*?)\r?$", head, re.M | re.I)
        if not h:
            return None
        return {x.strip(BLANKS) for x in h.group(1).split(",") if x.strip(BLANKS)}
    # R79: newer gh quotes each scope ('repo', 'workflow'); older gh (2.23 on Debian 12) prints them bare.
    return set(re.findall(r"'([^']+)'", m.group(1))) or {x.strip(BLANKS) for x in m.group(1).split(",") if x.strip(BLANKS)}


# ------------------------------------------------------------------------------------------------------------ G1.4

LOCKED_PATH = "BuildFailed"  # R346: what the runs of an account under a billing lock carried as their path (one sighting, 2026-11-22)


def unstarted_run(run: dict, repo: str | None) -> tuple[str, str]:
    """R346: whose matter it is that GitHub did not start this run (startup_failure, no job), by the path the run
    carries, in three answers. "stop": the account's or repository's. "file": the one workflow file it names (seen
    2026-12-20: a workflow it calls asks for more permission than the file allows it), which says nothing of the other
    files. "unsaid": neither can be read from it."""
    path = run.get("path") or ""
    if path == LOCKED_PATH:
        return "stop", zero_job_words(repo)
    page = f"its page on GitHub is where the reason stands: https://github.com/{repo_word(repo)}/actions/runs/{run.get('id')}"
    if path.startswith(".github/workflows/"):
        return "file", (f"GitHub did not start your workflow file {path} (run {run.get('id')}) and made no job of it, as when a workflow "
                        f"that it calls asks for more than the file allows it; {page}. This says nothing of your other workflow files")
    return "unsaid", (f"why GitHub did not start run {run.get('id')} could not be read from it: it names no workflow file; {page}")


def classify_run(run: dict | None, jobs: list[dict], repo: str | None = None, ours: bool = False) -> tuple[str, str]:
    """What one run says about whether GitHub starts jobs here. Returns (kind, words); kind is
    ok|stop|broken|file|unsaid|warn. `ours`: the run of the start test's own file, which calls nothing and asks for
    nothing, so a run of it that GitHub did not start is never that file's fault (R346)."""
    if run is None:
        return "warn", "no run appeared within the time limit, so whether GitHub starts jobs here was not seen"
    conclusion = run.get("conclusion")
    if conclusion == "startup_failure" and not jobs:
        return ("stop", zero_job_words(repo)) if ours else unstarted_run(run, repo)
    if conclusion == "failure" and not jobs:
        return "broken", f"the workflow file {run.get('path') or run.get('name')} is broken, so GitHub made no job"
    if jobs:
        return "ok", f"GitHub creates jobs here ({len(jobs)} job, {jobs[0].get('status')})"
    return "warn", f"a run ended {conclusion or run.get('status')} with no job; not enough to say"


def recent_runs(gh: GitHub, repo: str, rep: Report) -> bool:
    """Without the person's yes to the start test: read the last runs instead. False means setup must stop."""
    status, data = gh.api("GET", f"repos/{repo}/actions/runs?per_page=10")
    runs = (data or {}).get("workflow_runs", []) if status == 200 else None
    if runs is None:
        rep.warn(f"could not read the repository's runs ({answer_told(status, gh)})")  # R231
        return True
    if not runs:
        rep.warn("no runs to read: could not test whether GitHub starts jobs here")
        return True
    told = False
    for run in runs:
        if run.get("status") != "completed":
            continue
        s, jobs, part, why = jobs_of(gh, repo, run["id"])
        when = run.get("created_at", "?")
        if jobs is None:
            rep.warn(f"the last finished run ({when}): {jobs_unread(gh, repo, run['id'], s)}")
            return True
        kind, words = classify_run(run, jobs, repo)
        if kind == "stop":
            rep.stop(f"the last finished run ({when}): {words}")
            return False
        if kind == "ok":
            rep.ok(f"jobs start here (last finished run {when}, "
                   f"{f'{part} jobs read: {why}' if part else f'{len(jobs)} job(s)'})")
            return True
        if kind == "unsaid":
            rep.warn(f"the last finished run ({when}): {words}")
            return True
        if kind in ("broken", "file"):  # R346: one file's fault, told once; an older run may still show the account's stop
            if not told:
                rep.warn(f"the last finished run ({when}): {words}")
            told = True
    if not told:
        rep.warn("no finished run to read: could not test whether GitHub starts jobs here")
    return True


def start_test(gh: GitHub, host: Host, repo: str, rep: Report, wait_s: int = 90, poll_s: float = 5) -> bool:
    """G1.4: one job on a temporary branch whose only commit has no parent and holds only our workflow file, so
    none of the person's workflows runs and the default branch is never touched. The job waits on no machine; the
    run is cancelled and deleted and the branch deleted, and both are read back gone. False means setup must stop."""
    if lacks_workflow(host):
        # R246: the test's one file is a workflow file; GitHub refuses it with a bare 404 for a login without the
        # workflow permission. Read first: nothing is pushed, and the cause is said in our words.
        rep.warn("the start test was not run: its one file is a workflow file, which needs GitHub's workflow "
                 "permission, and your login does not have it (its scopes, read now); nothing was pushed. "
                 "Reading recent runs instead")
        return recent_runs(gh, repo, rep)
    branch = START_BRANCH_PREFIX + secrets.token_hex(4)
    ref_made = False
    run_id = None
    result = True
    try:
        try:
            blob = post(gh, f"repos/{repo}/git/blobs", {"content": START_WORKFLOW, "encoding": "utf-8"})
            tree = post(gh, f"repos/{repo}/git/trees",
                        {"tree": [{"path": START_FILE, "mode": "100644", "type": "blob", "sha": blob["sha"]}]})
            commit = post(gh, f"repos/{repo}/git/commits",
                          {"message": "Repo Minions start test (temporary branch)", "tree": tree["sha"],
                           "parents": []})
            post(gh, f"repos/{repo}/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
            ref_made = True
        except GitHubError as e:
            # GitHub's own answer naming the scope is said as before; any other refusal by R230's words (R246:
            # GitHub's bare 404 named nothing)
            own = e.data.get("message") if isinstance(e.data, dict) else None
            why = (f"the workflow scope is missing, as GitHub's own answer says (HTTP {e.status}: {str(own)[:160]})"
                   if isinstance(own, str) and "workflow" in own and e.status in (403, 404, 422)
                   and not spent(gh, e.status) else pushed_words(gh, host, repo, e.status, e.data))  # R231
            rep.warn(f"could not push the start test's branch: {why}; reading recent runs instead")
            return recent_runs(gh, repo, rep)
        run = None
        unread, no_list = False, ("", "")
        deadline = wait_s
        while deadline > 0:
            s, d = gh.api("GET", f"repos/{repo}/actions/runs?branch={branch}&per_page=5")
            runs = (d or {}).get("workflow_runs", []) if s == 200 else []
            unread = s != 200  # R235: the last answer of the runs list, kept to be said
            if unread:  # R377: worded now, before a later call's answer takes its place
                no_list = code_said(s, gh), github_next(s, repo, gh=gh)
            if runs:
                run = runs[0]
                run_id = run["id"]
                if run.get("status") == "completed" or jobs_of(gh, repo, run_id)[1]:
                    break
            if deadline == wait_s:  # G8.6: the deadline is said once the command really waits
                rep.ok("start test: waiting for GitHub's run of it, until "
                       f"{(host.now() + dt.timedelta(seconds=wait_s)).strftime('%H:%M:%SZ')} at the latest")
            host.sleep(poll_s)
            deadline -= poll_s
        js, jobs, _, _ = jobs_of(gh, repo, run_id) if run_id else (200, [], "", "")
        if run_id:
            s, d = gh.api("GET", f"repos/{repo}/actions/runs/{run_id}")
            if s == 200:
                run = d
        kind, words = classify_run(run, jobs or [], repo, ours=True)
        if run is None and unread:
            rep.warn(f"start test: GitHub's list of runs could not be read ({no_list[0]}), so "
                     "whether GitHub starts jobs here was not seen. "
                     + no_list[1])
        elif jobs is None:
            rep.warn(f"start test: {jobs_unread(gh, repo, run_id, js)}")
        elif kind == "ok":
            rep.ok(f"start test: {words}; it ran on no machine")
        elif kind == "stop":
            rep.stop(f"start test: {words}")
            result = False
        else:
            rep.warn(f"start test: {words}")
    finally:
        cleanup_start_test(gh, host, repo, branch if ref_made else None, run_id, rep)
    return result


def post(gh: GitHub, path: str, body: dict) -> dict:
    status, data = gh.api("POST", path, body)
    if status not in (200, 201):
        raise GitHubError(status, data)
    return data


def left_out(d, got: list, page: int) -> str:
    """R235: "" when GitHub's answer holds all it counts; else how much of it was read. The answer's own count is
    leaned on in one direction only: above the number read, or not given with a full page, it was not read whole."""
    n = d.get("total_count") if isinstance(d, dict) else None
    if isinstance(n, int) and not isinstance(n, bool):
        return f"{len(got)} of {n}" if n > len(got) else ""
    return f"the first {len(got)}" if len(got) >= page else ""


LIST_ANSWERS = 10  # R237: the bound: at most this many of GitHub's answers are read for one list
AT_THE_BOUND = f"the most this tool reads of one list: {LIST_ANSWERS} of GitHub's answers"


def read_on(gh: GitHub, path: str, key: str, page: int) -> tuple[int, list | None, str, str]:
    """R237: a list of GitHub's read to its end. The first answer as asked (path, unchanged); then, while GitHub's
    answer says there is more (its total_count above the number read, or with no count a full page of `page`), the
    next page (page=2, 3, ...), up to LIST_ANSWERS answers. Returns GitHub's status of the first answer, the items
    (None when the first answer was not read: never taken for none), and "" or what was read with why it stopped:
    part as left_out words it ("12 of 40", "the first 1000"), and why (the bound, or a later answer not read)."""
    s, d = gh.api("GET", path)
    items = d.get(key) if s == 200 and isinstance(d, dict) else None
    if not isinstance(items, list):
        return s, None, "", ""
    got = list(items)
    total = d.get("total_count")
    total = total if isinstance(total, int) and not isinstance(total, bool) else None
    last, n = len(items), 1

    def more() -> bool:
        return total > len(got) if total is not None else last >= page

    while more() and last > 0:
        if n >= LIST_ANSWERS:
            return 200, got, left_out({"total_count": total} if total is not None else {}, got, page), AT_THE_BOUND
        n += 1
        s2, d2 = gh.api("GET", f"{path}{'&' if '?' in path else '?'}page={n}")
        nxt = d2.get(key) if s2 == 200 and isinstance(d2, dict) else None
        if not isinstance(nxt, list):
            part = f"{len(got)} of {total}" if total is not None else f"the first {len(got)}"
            return 200, got, part, f"GitHub's answer {n} of that list could not be read ({answer_told(s2, gh)})"
        got += nxt
        last = len(nxt)
    if total is not None and total > len(got):  # the count says more, and GitHub's next answer held none
        return 200, got, f"{len(got)} of {total}", "GitHub's answers ended before the count it gave"
    return 200, got, "", ""


def jobs_of(gh: GitHub, repo: str, run_id) -> tuple[int, list[dict] | None, str, str]:
    """R235: GitHub's status, the run's jobs, "" or how many of them were read (left_out), and why the rest was not.
    The jobs in three answers: a list with jobs, an empty list, and None when they were not read. None is never taken
    for no jobs. R237: read on to the end of the list, within LIST_ANSWERS answers."""
    s, jobs, part, why = read_on(gh, f"repos/{repo}/actions/runs/{run_id}/jobs", "jobs", 30)
    if jobs is None:
        return s, None, "", ""
    return s, (jobs or (None if part else [])), part, why


def jobs_unread(gh: GitHub, repo: str, run_id, s: int) -> str:
    """R235: that a run's jobs were not read, with GitHub's answer named by what it was."""
    return (f"the jobs of run {run_id} could not be read ({code_said(s, gh)}), so nothing is said of them. "
            + github_next(s, repo, gh=gh))


def read_back_gone(gh: GitHub, host: Host, path: str) -> bool | None:
    """R82: True once GitHub answers 404. Asked up to three times, 3 s apart (a deletion can take a moment, and
    GitHub sometimes answers 5xx); then False when it still answers with the thing, None when it gave no clear
    answer: a third answer, never "left"."""
    s = 0
    for i in range(3):
        s, _ = gh.api("GET", path)
        if s == 404:
            return True
        if i < 2:
            host.sleep(3)
    return False if 200 <= s < 300 else None


def delete_said(gh: GitHub, path: str) -> str:
    """R351: asks GitHub to delete a thing of the start test's, and says what it answered to that, for a line whose read
    back gave no clear answer. Named at once, before the read back's own answers: each has its own reason."""
    s, _ = gh.api("DELETE", path)
    if 200 <= s < 300:
        return "GitHub took the delete, but"
    named = f"({answer_told(s, gh)}), and"
    if 400 <= s < 500 and s != 404:
        return f"it is not deleted as far as this tool knows: GitHub refused the delete {named}"
    return f"it is not known whether it was deleted: GitHub gave no clear answer to the delete {named}"


def not_read_back(what: str, deleted: str, repo: str, page: str) -> str:
    """R351: a delete whose read back gave no clear answer: what GitHub said to the delete, and the one next step."""
    return (f"start test: {what}: {deleted} gave no clear answer when asked whether it is gone (three tries); look for "
            f"it on https://github.com/{repo}/{page}, and delete it there if it is still there")


def cleanup_start_test(gh: GitHub, host: Host, repo: str, branch: str | None, run_id, rep: Report) -> None:
    """Cancel and delete the run, delete the branch, and read back that both are gone. Runs even after an error.
    R256: each line says only what was done and read. With no run seen (none in the wait, none at the one look after
    the branch is gone), the branch alone is said deleted, and the person is told that GitHub may still make a run
    later, that it waits for a machine that never comes until GitHub ends it, and where to see it."""
    left, unread = [], []
    took_run, late_read = bool(run_id), True

    def take(what: str, path: str, page: str, read: str = "") -> None:
        deleted = delete_said(gh, path)
        gone = read_back_gone(gh, host, read or path)
        if gone is False:
            left.append(what)
        elif gone is None:
            unread.append(not_read_back(what, deleted, repo, page))
    if run_id:
        s, d = gh.api("GET", f"repos/{repo}/actions/runs/{run_id}")
        if s == 200 and (d or {}).get("status") != "completed":
            gh.api("POST", f"repos/{repo}/actions/runs/{run_id}/cancel")
            for _ in range(12):
                s, d = gh.api("GET", f"repos/{repo}/actions/runs/{run_id}")
                if s != 200 or (d or {}).get("status") == "completed":
                    break
                host.sleep(3)
        take(f"run {run_id}", f"repos/{repo}/actions/runs/{run_id}", "actions")
    if branch:
        take(f"branch {branch}", f"repos/{repo}/git/refs/heads/{branch}", "branches", f"repos/{repo}/git/ref/heads/{branch}")
        if not run_id:
            # GitHub may make the run late, after the branch is gone: look once more and take it away too
            host.sleep(10)
            s, d = gh.api("GET", f"repos/{repo}/actions/runs?branch={branch}&per_page=5")
            late_read = s == 200
            if not late_read:  # R353: a list not read is never "no run was seen"
                rep.warn(f"start test: whether GitHub made a run of it late could not be read ("
                         f"{answer_told(s, gh)}); look for it on the repository's Actions page")
            for late in ((d or {}).get("workflow_runs", []) if s == 200 else []):
                gh.api("POST", f"repos/{repo}/actions/runs/{late['id']}/cancel")
                host.sleep(3)
                take(f"run {late['id']}", f"repos/{repo}/actions/runs/{late['id']}", "actions")
                took_run = True
    if branch or run_id:
        if left:
            rep.warn("start test: could not remove " + " and ".join(left) + "; remove it by hand")
        for words in unread:
            rep.warn(words)
        if not left and not unread:
            rep.ok("start test: the run and the branch are deleted, read back gone" if took_run else
                   "start test: the branch is deleted, read back gone" + ("; no run was seen, so none was deleted"
                                                                          if late_read else ""))
        if branch and not took_run:
            rep.warn(late_run_words(repo, branch))


def late_start_runs(gh: GitHub, host: Host, repo: str, rep: Report, delete: bool = False) -> None:
    """R257: a start-test run GitHub made after the test's wait stays on the repository, and nothing read it (seen
    2026-12-06). Every look reads the runs of the start test's workflow file once. Each run on a branch of ours is
    named; with the person's yes (--delete-start-test-runs) it is cancelled and deleted, and each is said in three
    answers: gone (read back), still there, could not be read. GitHub answers 404 for a workflow file it never ran
    here: no start test made a run, so there is nothing to name."""
    name = START_FILE.rsplit("/", 1)[1]
    s, d = gh.api("GET", f"repos/{repo}/actions/workflows/{name}/runs?per_page=100")
    if s == 404:
        return
    got = (d or {}).get("workflow_runs") if s == 200 and isinstance(d, dict) else None
    if not isinstance(got, list):
        rep.warn(f"start test: whether a run of an earlier start test is still on the repository could not be read "
                 f"({code_said(s, gh)}). " + github_next(s, repo, gh=gh))
        return
    part = left_out(d, got, 100)
    runs = [r for r in got if str(r.get("head_branch") or "").startswith(START_BRANCH_PREFIX)]
    if part:
        rep.warn(f"start test: GitHub's list of the start test's runs was read in part ({part}); "
                 "a run past it is not named here")
    if not runs:
        return
    if not delete:
        for r in runs:
            rep.warn(f"start test: a run of an earlier start test is still on the repository: {late_run_named(r)}")
        rep.need(f"say yes to delete {'it' if len(runs) == 1 else f'these {len(runs)} runs'} (a run that still "
                 f"waits is cancelled, then deleted; nothing else is touched); then run "
                 f"{C0}look {repo} --delete-start-test-runs{C1}", blocks=False)
        return
    for r in runs:
        run_id = r.get("id")
        if r.get("status") != "completed":
            gh.api("POST", f"repos/{repo}/actions/runs/{run_id}/cancel")
            for _ in range(12):
                cs, cd = gh.api("GET", f"repos/{repo}/actions/runs/{run_id}")
                if cs != 200 or (cd or {}).get("status") == "completed":
                    break
                host.sleep(3)
        deleted = delete_said(gh, f"repos/{repo}/actions/runs/{run_id}")
        gone = read_back_gone(gh, host, f"repos/{repo}/actions/runs/{run_id}")
        if gone:
            rep.ok(f"start test: deleted, read back gone: {late_run_named(r)}")
        elif gone is False:
            rep.warn(f"start test: still there after its delete: {late_run_named(r)}; remove it by hand on "
                     f"https://github.com/{repo}/actions")
        else:
            rep.warn(not_read_back(late_run_named(r), deleted, repo, "actions"))


def late_run_named(r: dict) -> str:
    """R257: a start-test run by what GitHub said of it, with nothing added."""
    state = r.get("status") or "?"
    if state == "completed" and r.get("conclusion"):
        state = f"completed, {r['conclusion']}"
    return f"run {r.get('id')} on the branch {r.get('head_branch')}, made {r.get('created_at') or '?'}, {state}"


def late_run_words(repo: str, branch: str) -> str:
    """R256: what may follow a start test that saw no run (seen 2026-12-06: GitHub made the run 3 min 44 s after the
    push, after the tool had stopped waiting and deleted its branch). No time is promised for this tool's own delete;
    GitHub's documented limit is named as GitHub's (docs.github.com/en/actions/reference/limits, Job queue time: "A
    job can be in the queue for 24 hours before it is automatically cancelled.", read 2026-12-06)."""
    return (f"start test: GitHub may still make a run of it later, on the deleted branch {branch}. Such a run waits "
            "for a machine that never comes, until GitHub ends it on its own after 24 hours (GitHub's documented "
            "limit for a job waiting for a self-hosted runner). To see it: the repository's Actions page, "
            f"https://github.com/{repo}/actions (a run named \"Repo Minions start test\"). Without your yes this tool "
            f"deletes nothing of it: your next look names it, and with your yes {C0}look {repo} "
            f"--delete-start-test-runs{C1} deletes it")


# ------------------------------------------------------------------------------------------------------------ G1.5

def check_secrets(gh: GitHub, repo: str, owner_kind: str | None, rep: Report) -> None:
    """G1.5: the names (never values) of the Actions secrets a job of this repository can read."""
    found: list[str] = []
    unread: list[str] = []

    def names(path: str, key: str, what: str) -> list | None:
        """R237: the list read to its end, within the bound; what was not read of it is named in unread."""
        s, got, part, why = read_on(gh, path, key, 100)
        if got is None:  # R350: a 404 too; GitHub gives a repository with no environment 200 and an empty list
            unread.append(f"{what} ({answer_told(s, gh)})")  # R377: with GitHub's answer, or that none came
            return None
        if part:
            unread.append(f"{what} beyond the {part} read ({why})")
        return got

    for x in names(f"repos/{repo}/actions/secrets?per_page=100", "secrets", "repository secrets") or []:
        found.append(x["name"])
    for env in names(f"repos/{repo}/environments?per_page=100", "environments", "environments") or []:
        for x in names(f"repos/{repo}/environments/{env['name']}/secrets?per_page=100", "secrets",
                       f"environment {env['name']}") or []:
            found.append(f"{x['name']} (environment {env['name']})")
    if owner_kind == "Organization":
        for x in names(f"repos/{repo}/actions/organization-secrets?per_page=100", "secrets",
                       "organisation secrets") or []:
            found.append(f"{x['name']} (organisation)")
    if found:
        rep.warn(f"{len(found)} secret(s) a job of this repository can read: {', '.join(found)} "
                 "(names only; a job on your computer can read their values)")
    elif unread:  # R235: a list that could not be read is not an empty one
        rep.warn("could not read: " + ", ".join(unread) + "; this tool does not know whether a job of this repository "
                 "can read a secret")
    else:
        rep.ok("no Actions secrets a job of this repository can read")
    if found and unread:
        rep.warn("could not read: " + ", ".join(unread))


# ------------------------------------------------------------------------------------------------------------ G1.6

def parse_meminfo(text: str) -> dict[str, int]:
    out = {}
    for line in lines_of(text):
        m = re.match(r"(\w+):\s+(\d+) kB", line)
        if m:
            out[m.group(1)] = int(m.group(2)) * 1024
    return out


def gb(n: int | float) -> str:
    return f"{n / 1024 ** 3:.1f} GB"


WIN_PORTS = {**{22: "remote login"}, **{n: "Windows' own services" for n in (135, 139, 445, 3389, 5040, 5357, 5985, 5986, 7680, 47001)}}
WIN_OWN = ("lsass.exe", "services.exe", "spoolsv.exe", "svchost.exe", "wininit.exe")  # Windows' own programs, on the ports it hands out itself


WIN_LAPTOP = "a laptop takes jobs only while it is awake, on the network and on mains power; this version has no way to change that on Windows"


def windows_idle_sleep(host: Host) -> int | None:
    """G8.58: after how many seconds without use this computer sleeps on mains power; 0 never; None not read. powercfg's words are in
    Windows' own language, so its two last numbers are read: mains power, then battery."""
    rc, out = host.run(["powercfg.exe", "/query", "SCHEME_CURRENT", "SUB_SLEEP", "STANDBYIDLE"])
    found = re.findall(r"(?m)0x([0-9a-fA-F]{8})[ \t\r]*$", out) if rc == 0 else []
    return int(found[-2], 16) if len(found) >= 2 else None


def not_walked_here(system: str) -> str:
    """G8.52, G8.58: what is said where this Windows is not the one setup was walked on, or was not read; "" on that one."""
    if system.startswith("Windows 11"):
        return ""
    return "setup was tried on Windows 11 alone, and " + (
        "which Windows this is was not read" if system == "Windows" else f"whether it works on {system} is not known")


def windows_job_tools(host: Host, rep: Report) -> None:
    """G8.87 (row R388): GitHub's own Windows computers have git and bash, and a person's often has neither, or git for the
    person alone. What a job meets then is read in GitHub's own code: actions/checkout downloads without git, and the
    runner ends a step whose shell it does not find."""
    git, why = host.for_jobs("git")
    bash, bash_why = ("", why) if why else host.for_jobs("bash")
    if why or bash_why:
        rep.warn(f"whether jobs here will find git and bash: not read ({why or bash_why})")
        return
    unread, ours = "", False
    try:
        ours = any(m.get("windows") for m in (load_state(host).get("runners") or {}).values())
    except RecordUnread as e:  # it read as look began and went wrong since: nothing is decided on it here, so the lines come all the same (R205)
        unread = e.why
    since = ("; the runner here has the PATH of the moment it started, so its jobs are sure to find what was installed after that once "
             "this computer has restarted") if ours else ""  # plain words, no warning: nobody could clear one
    if unread:
        since = f"; whether a runner of this tool is here already, with the PATH of the moment it started, was not read ({unread})"
    off = "" if git else host.git_off_path()
    if git:
        rep.ok(f"git for jobs: {git}{since}")
    else:
        rep.warn("git: jobs here will not find it" + (f", as its folder {off} is not on the PATH that every account has" if off else
                                                      ", as the one here is there for you alone" if host.which("git") else "")
                 + ". actions/checkout then downloads the files without git, and a step that calls git fails. If your jobs need git, "
                 + ("adding that folder to the PATH under System variables" if off else
                    "installing Git for Windows for every account of this computer") + " is your own step" + since)
    if not bash:
        rep.warn("bash: jobs here will not find it, so a step that says shell: bash fails. Steps with no shell named run in PowerShell"
                 + (". Git for Windows brings a bash in its bin folder, which its installer leaves off the PATH unless it is told "
                    "otherwise" if git or off else ""))
    elif ntpath.basename(ntpath.dirname(bash)).lower() == "system32":
        rep.warn(f"bash for jobs: {bash}, which is Windows' door to a Linux inside it (WSL) and not Git's bash: a step that says "
                 "shell: bash gets that one")
    else:
        rep.ok(f"bash for jobs: {bash}")


def windows_survey(host: Host, rep: Report, repo: str | None = None) -> dict:
    """G8.58: what kind of computer this is, on Windows. What was not read is said so, never guessed."""
    s = {"system": "Windows", "machine": host.machine(), "cores": host.cpu_count()}
    got, why = host.windows_now()
    s["os"] = got.get("system") or "Windows"
    s["mem"], s["mem_avail"] = got.get("memory") or (None, None)
    # G8.76 (row R331): "ok" for what was read, and what was not on a warn line of its own
    rep.ok(", ".join([s["os"], s["machine"]] + ([plural(s["cores"], "core")] if s["cores"] else [])
                     + ([gb(s["mem"]) + (f", {gb(s['mem_avail'])} available" if s["mem_avail"] else "")] if s["mem"] else [])))
    unread = [x for x, got in (("cores", s["cores"]), ("memory", s["mem"])) if not got]
    if unread:
        rep.warn(f"not read: {', '.join(unread)}")
    if not_walked_here(s["os"]):
        rep.warn(not_walked_here(s["os"]))
    drive = os.path.dirname(windows_places(host, "")["root"])
    free = host.disk_free(drive)
    if free:
        s["free"] = free[0]
        rep.ok(f"disk for the work folders: {drive}, {gb(free[0])} free of {gb(free[1])}")
    else:
        rep.warn(f"disk for the work folders: {drive}, free space not read")
    _, flag = host.power_now() or (255, 255)
    s["battery"] = None if flag == 255 else not flag & 128
    s["lid"] = got.get("lid")
    if s["battery"] or s["lid"]:
        rep.warn(("this computer has a battery: " if s["battery"] else "this computer has a lid: ") + WIN_LAPTOP)
    elif s["battery"] is None or s["lid"] is None:
        rep.warn("whether this computer is a laptop: not read")
    else:
        rep.ok("no battery and no lid: not a laptop")
    s["wifi_only"] = None if "network" not in got else got["network"] == 71  # Windows' number for a Wi-Fi adapter; 6 is a cable's
    (rep.ok if s["wifi_only"] is False else rep.warn)(
        f"network: not read ({why.get('network')})" if s["wifi_only"] is None else
        "on Wi-Fi: a job can be lost when the link drops" if s["wifi_only"] else "network: not Wi-Fi")
    idle = windows_idle_sleep(host)
    (rep.ok if idle == 0 else rep.warn)("sleep on mains power: " + (
        "not read" if idle is None else "off (never sleeps by itself)" if idle == 0 else
        f"after {idle // 60 or 1} min without use, also while a job runs"))
    setting, who = script_setting(host, "pwsh.exe" if host.which("pwsh.exe") else "powershell.exe")
    if setting == "blocked":
        rep.warn(f"script files are blocked here by {who}, and GitHub's runner starts every step of a job as one: setup stops while that is so. "
                 "It is not this tool's to change")
    elif setting == "unread":
        rep.warn(f"whether Windows lets script files run here could not be read ({who}): setup asks again, and stops if it cannot tell")
    else:
        rep.ok("script files: " + ("allowed here" if setting == "runs" else SCRIPTS_BEFORE_SETUP))
    windows_job_tools(host, rep)
    return s


def survey(host: Host, rep: Report, repo: str | None = None) -> dict:
    """G1.6: what kind of computer this is. Each part that cannot be read says "not read", never a guess."""
    if host.system() == "Windows":
        return windows_survey(host, rep, repo)
    s = {"system": host.system(), "machine": host.machine(), "cores": host.cpu_count()}
    if s["system"] == "Linux":
        osr = host.read("/etc/os-release") or ""
        m = re.search(r'^PRETTY_NAME="?([^"\n]+)', osr, re.M)
        s["os"] = m.group(1) if m else "Linux"
        mem = parse_meminfo(host.read("/proc/meminfo") or "")
        s["mem"] = mem.get("MemTotal")
        s["mem_avail"] = mem.get("MemAvailable")
        s["swap_used"] = (mem["SwapTotal"] - mem["SwapFree"]) if "SwapTotal" in mem and "SwapFree" in mem else None
        if host.which("systemctl") and systemd_runs_here(host) is False:  # R155: look says it before setup is asked
            rep.warn(no_systemd_words("setup stops before it changes anything."))
    elif s["system"] == "Darwin":
        rc, out = host.run(["sw_vers", "-productVersion"])
        s["os"] = f"macOS {out.strip(BLANKS)}" if rc == 0 else "macOS"
        rc, out = host.run(["sysctl", "-n", "hw.memsize"])
        s["mem"] = int(out.strip(BLANKS)) if rc == 0 and out.strip(BLANKS).isdigit() else None
        s["mem_avail"] = None
        rc, out = host.run(["sysctl", "-n", "vm.swapusage"])
        m = re.search(r"used = ([\d.]+)M", out) if rc == 0 else None
        s["swap_used"] = int(float(m.group(1)) * 1024 ** 2) if m else None
    else:
        s["os"], s["mem"], s["mem_avail"], s["swap_used"] = s["system"] or "unknown", None, None, None
    mem = gb(s["mem"]) if s["mem"] else "memory not read"
    avail = f", {gb(s['mem_avail'])} available" if s.get("mem_avail") else ""
    rep.ok(f"{s['os']}, {s['machine']}, {plural(s['cores'], 'core') if s['cores'] else 'cores not read'}, {mem}{avail}")
    if s["swap_used"] is None:
        rep.warn("swap in use: not read")
    elif s["swap_used"] > 512 * 1024 ** 2:
        rep.warn(f"{gb(s['swap_used'])} of swap in use now: jobs here will be slower while that lasts")
    else:
        rep.ok(f"swap in use: {gb(s['swap_used'])}")
    home = host.home()
    s["disk"] = disk_kind(host, home)
    free = host.disk_free(home)
    if free:
        s["free"] = free[0]
        rep.ok(f"disk for the work folders: {s['disk']}, {gb(free[0])} free of {gb(free[1])}")
    else:
        rep.warn(f"disk for the work folders: {s['disk']}, free space not read")
    s["sleep_delay"] = sleep_delay(host)
    if s["sleep_delay"] is None:
        rep.warn("the delay a sleep gets while a job runs: not read")
    else:
        rep.ok(f"a sleep asked while a job runs is put off by at most {s['sleep_delay']} s (logind's delay)")
    s["battery"] = has_battery(host)
    if s["battery"] is None:
        rep.warn("battery: not read")
    elif s["battery"]:
        rep.warn("this computer has a battery: " + laptop_words(repo))
    s["lid"] = has_lid(host)  # G11.1: a battery OR a lid makes a laptop (a laptop on mains with its battery out)
    if s["lid"] and not s["battery"]:
        rep.warn("this computer has a lid: " + laptop_words(repo))
    elif s["battery"] is False and s["lid"] is False:
        rep.ok("no battery and no lid: not a laptop")
    s["wifi_only"] = wifi_only(host)
    if s["wifi_only"] is None:
        rep.warn("network: not read")
    elif s["wifi_only"]:
        rep.warn("on Wi-Fi only: a job can be lost when the link drops")
    else:
        rep.ok("network: wired or not Wi-Fi")
    sleep = sleep_setting(host)
    (rep.ok if sleep and "off" in sleep else rep.warn)(f"sleep: {sleep or 'not read'}")
    return s


VIRTUAL_DISK = "disk kind not known (virtual)"
VIRTUAL_VENDORS = re.compile(r"qemu|virtio|vmware|vbox|virtual|xen|red hat", re.I)


def virtual_disk(host: Host, block: str) -> bool | None:
    """G1.13: Linux reports a virtio disk as rotating, so a virtual disk's kind cannot be read from it (seen, C7).
    None: whether it is one was not read, as the program did not answer in time (R267)."""
    if re.match(r"(?:vd|xvd)[a-z]+$", os.path.basename(block)):
        return True
    for f in ("device/vendor", "device/model"):
        v = host.read(f"{block}/{f}")
        if v and VIRTUAL_VENDORS.search(v):
            return True
    rc, out = host.run(["systemd-detect-virt", "--vm"])
    return None if late(out) else rc == 0 and out.strip(BLANKS) not in ("", "none")


def disk_kind(host: Host, path: str) -> str:
    if host.system() == "Darwin":
        rc, out = host.run(["diskutil", "info", "/"])
        m = re.search(r"Solid State:\s*(\w+)", out) if rc == 0 else None
        return ("SSD" if m.group(1) == "Yes" else "spinning disk") if m else "disk kind not read"
    dev = host.dev_of(path)
    if not dev:
        return "disk kind not read"
    seen = set()
    todo = [host.realpath(f"/sys/dev/block/{dev[0]}:{dev[1]}")]
    while todo:
        d = todo.pop()
        if d in seen or not d.startswith("/sys"):
            continue
        seen.add(d)
        rot = host.read(f"{d}/queue/rotational")
        if rot is not None and rot.strip(BLANKS) in ("0", "1"):
            virtual = virtual_disk(host, d)
            if virtual is None:
                return "disk kind not read"
            if virtual:
                return VIRTUAL_DISK
            return "spinning disk" if rot.strip(BLANKS) == "1" else "SSD"
        slaves = host.listdir(f"{d}/slaves")
        todo += [host.realpath(f"/sys/class/block/{x}") for x in slaves]
        parent = os.path.dirname(d)
        if parent != d:
            todo.append(parent)
    return "disk kind not read"


def has_battery(host: Host) -> bool | None:
    if host.system() == "Darwin":
        rc, out = host.run(["pmset", "-g", "batt"])
        return ("InternalBattery" in out) if rc == 0 else None
    if host.system() != "Linux":
        return None
    for name in host.listdir("/sys/class/power_supply"):
        if (host.read(f"/sys/class/power_supply/{name}/type") or "").strip(BLANKS) == "Battery":
            return True
    return False


LOGIND_DELAY = ["busctl", "get-property", "org.freedesktop.login1", "/org/freedesktop/login1",
                "org.freedesktop.login1.Manager", "InhibitDelayMaxUSec"]


def sleep_delay(host: Host) -> int | None:
    """G4.9 (R48): how long this computer puts off a sleep while our delay lock is held, in whole seconds, read from
    logind (no admin rights needed); None when it could not be read."""
    if host.system() != "Linux":
        return None
    rc, out = host.run(LOGIND_DELAY)
    m = re.fullmatch(r"t (\d+)", out.strip(BLANKS)) if rc == 0 else None
    return int(m.group(1)) // 1_000_000 if m else None


def sleep_delay_words(seconds: int | None) -> str:
    if seconds is None:
        return "a little later (how much later could not be read on this computer)"
    if seconds == 0:
        return "at once"
    return f"about {seconds} seconds later (this computer's own delay)"


def power_source(host: Host) -> str | None:
    """G11.2: "battery" when this computer has a battery and no outside power is online, "mains" when outside power
    is online or there is no battery, None when it could not be read (not Linux)."""
    if host.system() == "Windows":
        line, flag = host.power_now() or (255, 255)  # G8.54: Windows' own words: 0 no outside power, 1 outside power, 255 not known
        return "mains" if line == 1 or (flag != 255 and flag & 128) else "battery" if line == 0 else None
    if host.system() != "Linux":
        return None
    battery, outside = False, False
    for name in host.listdir("/sys/class/power_supply"):
        kind = (host.read(f"/sys/class/power_supply/{name}/type") or "").strip(BLANKS)
        if kind == "Battery":
            battery = True
        elif kind in ("Mains", "USB", "USB_C", "USB_PD") and \
                (host.read(f"/sys/class/power_supply/{name}/online") or "").strip(BLANKS) == "1":
            outside = True
    return "battery" if battery and not outside else "mains"


def has_lid(host: Host) -> bool | None:
    """G11.1: a lid switch the system knows of (Linux: ACPI lists it)."""
    if host.system() != "Linux":
        return None
    return bool(host.listdir("/proc/acpi/button/lid"))


def default_route_iface(route_text: str) -> str | None:
    for line in lines_of(route_text)[1:]:
        f = words_of(line)
        if len(f) > 2 and f[1] == "00000000":
            return f[0]
    return None


def wifi_only(host: Host) -> bool | None:
    if host.system() != "Linux":
        return None
    iface = default_route_iface(host.read("/proc/net/route") or "")
    if not iface:
        return None
    return bool(host.listdir(f"/sys/class/net/{iface}/wireless")) or \
        host.read(f"/sys/class/net/{iface}/phy80211/name") is not None


def sleep_setting(host: Host) -> str | None:
    if host.system() == "Darwin":
        rc, out = host.run(["pmset", "-g"])
        m = re.search(r"^\s*sleep\s+(\d+)", out, re.M) if rc == 0 else None
        if not m:
            return None
        return "off (never sleeps by itself)" if m.group(1) == "0" else f"after {m.group(1)} min idle"
    if host.system() == "Linux" and host.which("systemctl"):
        # R167 (rule 30, ONE CALL, ONE UNIT): each target read by a call of its own
        outs = [host.run(systemctl("is-enabled", t))[1] for t in ("sleep.target", "suspend.target")]
        if any(late(o) for o in outs):  # R267: not read, never "may sleep" from a target that gave no answer
            return None
        states = [(words_of(o) or [""])[0] for o in outs]
        if all(x == "masked" for x in states):
            return "off (sleep and suspend masked)"
        if any(states):
            return "the system may sleep (sleep.target not masked)"
    return None


# ------------------------------------------------------------------------------------------------------------ G1.7

UPKEEP_PORTS = {22: "remote login", 53: "name service", 67: "address service", 68: "address service",
                123: "time service", 5353: "local name discovery", 5355: "local name resolution"}


def listening_ports(tcp_text: str) -> set[int]:
    """Ports in LISTEN state (0A) on an address other than loopback, from /proc/net/tcp or tcp6."""
    ports = set()
    for line in lines_of(tcp_text)[1:]:
        f = words_of(line)
        if len(f) < 4 or f[3] != "0A":
            continue
        addr, port = f[1].rsplit(":", 1)
        # Loopback is all of 127.0.0.0/8 (a stock Ubuntu's own name service listens on 127.0.0.53), ::1, and
        # 127.x mapped into IPv6; the first byte of an IPv4 address is the last pair of hex digits here.
        if (len(addr) == 8 and addr.endswith("7F")) or addr == "00000000000000000000000001000000" or (
                len(addr) == 32 and addr.startswith("0000000000000000FFFF0000") and addr.endswith("7F")):
            continue
        ports.add(int(port, 16))
    return ports


LIVE_UNREAD = "what else it serves could not be read"  # R266: a late read of ports or containers, kept for setup


def what_lives_here(host: Host, rep: Report, show_names: bool = False, repo: str | None = None) -> dict:
    """G1.7: what a job could disturb or be disturbed by. On a shared computer other users' things are counted,
    never named: only what is the person's own is named (their rootless containers, runner services that run as
    them). Port numbers are named; they say nothing of whose they are."""
    out = {"ports": set(), "containers": [], "shared_containers": 0, "runners": [], "others_runners": 0, "ours": []}
    # Our own runner, after setup, is neither "other" nor the person's own: it runs as minions-runner (P1a).
    ours = {r.get("unit") for r in (load_state(host).get("runners") or {}).values()}
    if host.system() == "Linux":
        for f in ("/proc/net/tcp", "/proc/net/tcp6"):
            out["ports"] |= listening_ports(host.read(f) or "")
    elif host.system() == "Darwin":
        rc, text = host.run(["netstat", "-an", "-p", "tcp"])
        if late(text):  # R266: never "no port open" from a netstat that gave no answer
            out["ports_late"] = late_words("netstat, asked which ports are open to the network,", text,
                                           "so they were not read")
        elif rc == 0:
            for line in lines_of(text):
                m = re.match(r"tcp\S*\s+\d+\s+\d+\s+(\S+)\.(\d+)\s+\S+\s+LISTEN", line)
                if m and not m.group(1).startswith(("127.", "::1")):
                    out["ports"].add(int(m.group(2)))
    upkeep_ports = UPKEEP_PORTS
    if host.system() == "Windows":  # G8.58
        got, why = host.windows_now()
        held = got.get("ports") or []
        out["ports"] = {n for n, _ in held}
        theirs = {n for n, who in held if n not in WIN_PORTS and not (n >= 49152 and who in WIN_OWN)}
        upkeep_ports = {n: WIN_PORTS.get(n, "Windows' own services") for n in out["ports"] - theirs}
        if "ports" not in got:
            out["ports_late"] = f"which ports are open to the network could not be read ({why['ports']})"
    for tool in ("docker", "podman"):
        if host.which(tool):
            rc, text = host.run([tool, "ps", "--format", "{{.Names}}"])
            if late(text):  # R266: a program that gave no answer is not one this account may not ask
                out["containers_late"] = late_words(f"{tool}, asked which containers run,", text,
                                                    "so they were not listed")
                rep.warn(out["containers_late"])
            elif rc != 0:
                rep.warn(f"{tool} is installed but its containers could not be listed from this account")
            elif tool == "podman":
                out["containers"] += [f"{x} (podman, yours)" for x in words_of(text)]
            else:
                # docker's service is shared by every account allowed to use it: counted, not named
                out["shared_containers"] += len(words_of(text))
    out["runners_unread"] = []  # R260: a list of systemd's that was not read, said beside the count, never silence
    if host.system() == "Linux" and host.which("systemctl"):
        rc, text = host.run(systemctl("list-units", "--all", "--plain", "--no-legend",
                                     "actions.runner.*"))
        loaded = sorted({words_of(x)[0] for x in lines_of(text) if x.strip(BLANKS)}) if rc == 0 else None
        if loaded is None:
            out["runners_unread"].append(("only the ones with a unit file", "systemd's list of loaded units could not "
                                          f"be read ({first_words(rc, text)})"))
        # R260 (as R210 reads them for uninstall): a runner service that is disabled and does not run is often not
        # loaded (seen on systemd 255), so systemd's unit files are read too, and a unit in both is counted once
        files_u, why_u = own_unit_files(host)
        if files_u is None:
            out["runners_unread"].append(("only the loaded ones", f"systemd's unit files could not be read ({why_u})"))
        if loaded is not None or files_u is not None:
            me = host.user()
            for unit in sorted(set(loaded or []).union(u for u in files_u or [] if u.startswith("actions.runner."))):
                if unit in ours:
                    out["ours"].append(unit)
                    continue
                urc, owner = host.run(systemctl("show", "-p", "User", "--value", unit))
                if late(owner):  # R267: whose it is was not read, so it is not counted as another person's
                    out["runners_unread"].append(("", late_words("systemctl, asked as whom a runner service runs,",
                                                                 owner, "so that one is not counted")))
                elif urc == 0 and owner.strip(BLANKS) == me:
                    out["runners"].append(unit)
                else:
                    out["others_runners"] += 1
    elif host.system() == "Darwin":
        rc, text = host.run(["launchctl", "list"])
        if late(text):  # R266: never a count of none from a launchctl that gave no answer
            out["runners_unread"].append(("", late_words("launchctl, asked which services run,", text,
                                                         "so they were not read")))  # "": nothing was counted
        elif rc == 0:
            out["runners"] = [words_of(x)[-1] for x in lines_of(text) if "actions.runner." in x]
    elif host.system() == "Windows":
        if "runners" not in got:
            out["runners_unread"].append(("", f"Windows' list of services could not be read ({why['runners']})"))
        names = got.get("runners") or []
        out["ours"] = [x for x in names if x in ours]
        out["others_runners"] = len(names) - len(out["ours"])  # as whom each runs is not asked; a service runs as its own account
    ports = sorted(out["ports"])
    # R75: the computer's own upkeep (remote login and the like) is normal on every Linux machine: an ok line that
    # says what it is, so an agent does not turn it into a question for the person; any other port stays a warn.
    upkeep = [p for p in ports if p in upkeep_ports]
    other = [p for p in ports if p not in upkeep_ports]
    if upkeep:
        rep.ok(f"{plural(len(upkeep), 'port')} open to the network for this computer's own upkeep: "
               + (", ".join(f"{p} ({upkeep_ports[p]})" for p in upkeep) if upkeep_ports is UPKEEP_PORTS else "; ".join(
                   f"{what}: {', '.join(str(p) for p in upkeep if upkeep_ports[p] == what)}"
                   for what in sorted({upkeep_ports[p] for p in upkeep}, reverse=True)))
               + "; normal on most computers, not counted as something live")
    if other:
        rep.warn(f"{plural(len(other), 'port')} open to the network here: {', '.join(map(str, other[:20]))}"
                 f"{' ...' if len(other) > 20 else ''}")
    if out.get("ports_late"):
        rep.warn(out["ports_late"])
    elif not ports:
        rep.ok("no port open to the network")
    if out["containers"]:
        # G1.16, rule 18: their names may be the person's projects; counted, named only on `--show-names`.
        rep.warn(f"{len(out['containers'])} container(s) of yours running: " + (
            ', '.join(out['containers'][:20]) if show_names else f"not named here ({C0}look {repo_word(repo)} --show-names{C1} names them{placed(repo)})"))
    if out["shared_containers"]:
        rep.warn(f"{out['shared_containers']} container(s) running on this computer's shared container service "
                 "(not named: they may be another person's)")
    if out["ours"]:
        rep.ok(f"this tool's own runner here: {', '.join(out['ours'])}")
    unread = out["runners_unread"]
    # R260: a count from a list that was not read whole says what it counted; with nothing counted, the line says
    # what was not read, and no number stands as if whole
    part = f"; {unread[0][0]} were counted: {unread[0][1]}" if len(unread) == 1 and unread[0][0] else ""
    if len(unread) > 1 or (unread and not unread[0][0]):
        rep.warn("runner services here: not counted: " + "; ".join(why for _, why in unread))
    elif out["runners"] or out["others_runners"]:
        if out["runners"]:
            rep.warn(f"{len(out['runners'])} other runner service(s) of yours here: " + (
                ', '.join(out['runners'][:10]) if show_names else f"not named here ({C0}look {repo_word(repo)} --show-names{C1} names them{placed(repo)})")
                + part)
        if out["others_runners"]:
            rep.warn(f"{out['others_runners']} other runner service(s) here that do not run as you (not named)" + part)
    elif unread:
        rep.warn(f"runner services here: none counted, but not every list was read: {unread[0][1]}, so a runner "
                 "service here may not be counted")
    # R72: any port open to the network counts, but the computer's own upkeep (remote login, name service, address
    # and time service, local name discovery); a container counts too.
    live = [p for p in ports if p not in upkeep_ports]
    what = ([f"port(s) open to the network: {', '.join(map(str, live[:10]))}{' ...' if len(live) > 10 else ''}"]
            if live else [])
    if out["containers"] or out["shared_containers"]:
        what.append(f"{len(out['containers']) + out['shared_containers']} container(s) running")
    seen = bool(what)
    late_live = [x for x in (out.get("ports_late"), out.get("containers_late")) if x]
    if late_live:  # R266: what was not read is never "serves nothing": setup asks, as for something live
        what.append(f"{LIVE_UNREAD}: " + "; ".join(late_live))
    serves = bool(what)
    out["serves"], out["serves_what"] = serves, "; ".join(what)
    if seen:
        rep.warn("this computer looks like it serves something live: setup will ask you to choose another "
                 "computer or to say yes in words")
    elif serves:
        rep.warn("whether this computer serves something live could not be read whole (said above): setup will ask "
                 "you to choose another computer or to say yes in words")
    return out


# ------------------------------------------------------------------------------------------------------------ G1.8

def strip_comment(s: str) -> str:
    out, q = [], None
    for ch in s:
        if q:
            out.append(ch)
            if ch == q:
                q = None
        elif ch in "'\"":
            q = ch
            out.append(ch)
        elif ch == "#":
            break
        else:
            out.append(ch)
    return "".join(out).rstrip(BLANKS)


def parse_labels(value: str) -> list[str]:
    v = value.strip(BLANKS)
    if v.startswith("[") and v.endswith("]"):
        v = v[1:-1]
        return [x.strip(BLANKS).strip("'\"") for x in v.split(",") if x.strip(BLANKS)]
    return [v.strip("'\"")] if v else []


PUBLISH_STEPS = (  # G3.3: a step that publishes or deploys, by what it runs or uses
    (r"\bnpm\s+publish\b", "runs npm publish"),
    (r"\b(?:twine\s+upload|poetry\s+publish|uv\s+publish|flit\s+publish)\b", "uploads a Python package"),
    (r"\bdocker\s+(?:image\s+)?push\b", "pushes a container image"),
    (r"\bgh\s+release\b", "makes a GitHub release"),
    (r"\bcargo\s+publish\b|\bgem\s+push\b", "publishes a package"),
    (r"uses:\s*[^@\s]*(?:deploy|publish|release|pages)[^@\s]*@", "uses a deploy or release action"),
)
PUBLISH_SECRET = re.compile(r"DEPLOY|PUBLISH|RELEASE|NPM|PYPI|DOCKER|REGISTRY|CARGO|GEM_HOST", re.I)


def read_workflow(text: str) -> list[dict]:
    """A small line reader for the parts of a workflow `look` and `move` need, per job: its runs-on labels and the
    lines they sit on, setup actions, sudo, container and services, its name, environment, the secrets it names and
    the steps that publish. Not a YAML parser: anything it cannot follow is reported as not read."""
    jobs: list[dict] = []
    lines = yaml_lines(text)
    in_jobs = False
    job_indent = None
    job = None
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = strip_comment(raw)
        at = i
        i += 1
        if not line.strip(BLANKS):
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = line.strip(BLANKS)
        if indent == 0:
            in_jobs = body == "jobs:"
            job = None
            job_indent = None
            continue
        if not in_jobs:
            continue
        if job_indent is None and re.match(r"^[A-Za-z0-9_-]+:\s*$", body):
            job_indent = indent
        if indent == job_indent and re.match(r"^[A-Za-z0-9_-]+:\s*$", body):
            job = {"id": body[:-1], "runs_on": None, "setup": [], "sudo": False, "container": False,
                   "services": False, "name": None, "environment": False, "secrets": set(), "publishes": [],
                   "runs_on_at": None, "key_indent": None}
            jobs.append(job)
            continue
        if job is None:
            continue
        if job["key_indent"] is None and indent > job_indent:
            job["key_indent"] = indent
        top = indent == job["key_indent"]
        job["secrets"] |= set(re.findall(r"secrets\.([A-Za-z0-9_]+)", line))
        for pat, words in PUBLISH_STEPS:
            if re.search(pat, line) and words not in job["publishes"]:
                job["publishes"].append(words)
        if top and re.match(r"^environment:", body):
            job["environment"] = True
        m = re.match(r"^name:\s*(.+)$", body)
        if top and m:
            job["name"] = m.group(1).strip(BLANKS).strip("'\"")
        m = re.match(r"^runs-on:\s*(.*)$", body)
        if top and m:
            val = m.group(1).strip(BLANKS)
            if val == "":
                labels = []
                while i < len(lines):
                    nxt = strip_comment(lines[i]).strip(BLANKS)
                    if nxt.startswith("- "):
                        labels.append(nxt[2:].strip(BLANKS).strip("'\""))
                        i += 1
                    else:
                        break
                job["runs_on"] = labels or None
            elif val.startswith(("group:", "labels:")) or "${{" in val:
                job["runs_on"] = "expression" if "${{" in val else "not read"
            else:
                job["runs_on"] = parse_labels(val)
            job["runs_on_at"] = (at, i)
            continue
        m = re.match(r"^-?\s*uses:\s*actions/(setup-[A-Za-z0-9_-]+)@", body)
        if m:
            job["setup"].append(m.group(1))
        if re.search(r"(^|[\s;&|(])sudo\s", body.lstrip("- ")):
            job["sudo"] = True
        if top and re.match(r"^container:", body):
            job["container"] = True
        if top and re.match(r"^services:", body):
            job["services"] = True
    return jobs


def read_triggers(text: str) -> dict:
    """The workflow's `on:` events, and whether a push of a tag starts it (G3.3)."""
    events: set[str] = set()
    tag_push = False
    lines = yaml_lines(text)
    i = 0
    while i < len(lines):
        line = strip_comment(lines[i])
        i += 1
        m = re.match(r"^(?:on|\"on\"|'on'|true):\s*(.*)$", line)
        if not m:
            continue
        val = m.group(1).strip(BLANKS)
        if val:
            events |= set(parse_labels(val))
            break
        ev_indent = None
        current = None
        while i < len(lines):
            sub = strip_comment(lines[i])
            if sub.strip(BLANKS) and len(sub) - len(sub.lstrip(" ")) == 0:
                break
            i += 1
            if not sub.strip(BLANKS):
                continue
            ind = len(sub) - len(sub.lstrip(" "))
            body = sub.strip(BLANKS)
            if ev_indent is None:
                ev_indent = ind
            if ind == ev_indent:
                if body.startswith("- "):
                    events.add(body[2:].strip(BLANKS).strip("'\""))
                    continue
                current = body.split(":", 1)[0].strip(BLANKS).strip("'\"")
                events.add(current)
            elif current == "push" and re.match(r"^tags(?:-ignore)?:", body):
                tag_push = True
        break
    return {"events": events, "tag_push": tag_push}


HOSTED = {"ubuntu": "Linux", "macos": "Darwin", "windows": "Windows"}


NOT_OURS = "asks for a runner that is not ours"


def judge_job(job: dict, system: str) -> tuple[str, str]:
    """Can this job move to this computer? (kind, words); kind is ok|warn|stay."""
    ro = job["runs_on"]
    if ro in (None, "not read"):
        return "warn", "runs-on not read"
    if ro == "expression":
        return "warn", "runs-on is chosen when the job runs; not read"
    labels = [x.lower() for x in ro]
    needs = []
    if job["setup"]:
        needs.append("downloads its tools (" + ", ".join(job["setup"]) + ")")
    if job["sudo"]:
        needs.append("uses sudo, and the runner's user has no admin rights")
    if job["container"] or job["services"]:
        needs.append("needs containers, which the runner's user cannot start by default")
    hosted_os = [HOSTED[k] for k in HOSTED for x in labels if x.startswith(k + "-") or x == k + "-latest"]
    # R279: the GitHub-hosted labels that made the judgement are named, never another of the job's labels
    hosted = ", ".join(x for x in ro if any(x.lower().startswith(k + "-") or x.lower() == k + "-latest" for k in HOSTED))
    if hosted_os:
        if hosted_os[0] != system:
            return "stay", f"asks for GitHub's {hosted}; this computer is {system}, so it stays on GitHub"
        kind = "warn" if job["sudo"] or job["container"] or job["services"] else "ok"
        return kind, f"on GitHub's {hosted} now; can move here" + ("; " + "; ".join(needs) if needs else "")
    other = next((k for k, v in OUR_LABELS.items() if v in labels and k != system), None)
    if other and all(x.startswith("minions") for x in labels):  # G8.61: this tool's own, for the other kind of computer
        return "stay", f"asks for this tool's runner on a {other} computer ({', '.join(ro)}); this computer is {system}"
    return "warn", f"{NOT_OURS} ({', '.join(ro)})"


def look_job_line(path: str, triggers: dict, job: dict, survey_: dict, repo: str | None = None) -> tuple[str, str]:
    """G1.15: look judges a job with move's own function (plan_job), so both say the same thing in the same words."""
    system = survey_.get("system") or "Linux"
    machine = survey_.get("machine") or "x86_64"
    kind, words, _ = plan_job(path, triggers, job, system, machine, runner_labels(survey_), set())
    if kind == "move":
        _, jw = judge_job(job, system)
        extra = jw.split("can move here", 1)[1] if "can move here" in jw else ""
        return "ok", f"can move here: {words}{extra}"
    if kind == "here":
        return "ok", words
    if kind == "publish":
        step = include_step(repo, path, job["id"])
        if step is None:  # rule 31 (vi): no command can name it on one line; renaming it is the step that is left
            return "warn", (f"publishes or deploys ({words}): it is left as it is, and moves only with your word for "
                            f"this job; {include_unnamable(path, job['id'], f'{C0}look {repo_word(repo)}{C1}')}")
        return "warn", (f"publishes or deploys ({words}): it is left as it is, and moves only with your word for "
                        f"this job ({C0}{step}{C1})")
    return "warn", words


def check_workflows(gh: GitHub, repo: str, survey_: dict, rep: Report) -> list[dict]:
    s, d = gh.api("GET", f"repos/{repo}/contents/.github/workflows")
    if s == 404:
        rep.ok("no workflows yet: nothing to move")
        return []
    if s != 200 or not isinstance(d, list):
        rep.warn(f"could not list the workflows ({answer_told(s, gh)})")  # R231
        return []
    found = []
    for f in d:
        if not f.get("name", "").endswith((".yml", ".yaml")):
            continue
        fs, fd = gh.api("GET", f"repos/{repo}/contents/{f['path']}")
        text, why = workflow_text(fd)
        if fs == 200 and text is None:
            rep.warn(f"{f['path']}: {why}, so this tool neither reads nor changes it. {unread_step(why)}, then run "
                     f"look again to have it read")
            continue
        if fs != 200:
            rep.warn(f"{f['path']}: could not read ({answer_told(fs, gh)})")  # R231
            continue
        jobs = read_workflow(text)
        if not jobs:
            rep.warn(f"{f['path']}: no job read")
        triggers = read_triggers(text)
        for job in jobs:
            kind, words = look_job_line(f["path"], triggers, job, survey_, repo)
            (rep.ok if kind == "ok" else rep.warn)(f"{f['path']} job {job['id']}: {words}")
            found.append({"file": f["path"], **job, "kind": kind})
    return found


# ------------------------------------------------------------------------------------------------------------ G1.9

def read_cost_rule(page: str) -> list[str] | None:
    """The items of GitHub's list of uses that do not reduce the included usage, or None when it is not found."""
    text = page.split("__NEXT_DATA__")[0]
    text = html.unescape(re.sub(r"<[^>]+>", "\n", text))
    lines = [re.sub(r"\s+", " ", x).strip() for x in lines_of(text)]  # a page's words for a quote, not items
    lines = [x for x in lines if x]
    try:
        i = lines.index(COST_LIST_HEAD)
    except ValueError:
        return None
    items, cur = [], ""
    for x in lines[i + 1:i + 12]:
        cur = (cur + " " + x).strip(BLANKS) if cur else x
        if cur.endswith("."):
            items.append(cur.replace(" .", "."))
            cur = ""
        if len(items) >= 2 and items[-1].startswith("Self-hosted"):
            break
    return items or None


def check_cost_rule(host: Host, rep: Report) -> str:
    """G1.9: GitHub's own sentence, with the date read, as look's own line; never a guess. Returns the block's line
    (G7.13: a pointer only), said by the caller as the block's last line."""
    when = host.now().strftime("%Y-%m-%d %H:%M UTC")
    try:
        items = read_cost_rule(host.fetch(COST_URL))
    except Exception:  # noqa: BLE001 - any failure to read is said as such
        items = None
    if items and any(x.startswith("Self-hosted runners") for x in items):
        keep_cost_read(host, items)  # G5.10: the watch compares against it once a week
    if not items or not any(x.startswith("Self-hosted runners") for x in items):
        rep.warn(f"I could not read GitHub's rule today ({when}): see {COST_URL}")
        return "I could not read GitHub's page about charges today."
    rep.ok(f"GitHub's billing page, read {when}, lists \"Self-hosted runners\" among the uses that do not reduce "
           "the included usage (its words: \"" + COST_LIST_HEAD + " " + " ".join(items) + "\"). In December 2025 "
           "GitHub announced a charge for self-hosted runner use and postponed it. Artifact and cache storage "
           f"count the same whichever computer ran the job. Source: {COST_URL}")
    return COST_POINTER


COST_EVERY_S = 7 * 24 * 3600  # G5.10: the watch reads GitHub's cost rule again once a week


def keep_cost_read(host: Host, items: list[str]) -> None:
    data = load_state(host)
    data["cost"] = {"items": items, "time": stamp(host.now())}
    save_state(host, data)


def cost_weekly(host: Host, data: dict) -> None:
    """G5.10 (R16): once a week the watch reads GitHub's cost rule again (GitHub's documentation site, not its API:
    no call of the person's API limit). A changed sentence is kept with both versions and dates for the next
    `status`; a page that cannot be read is journaled, never taken for a change."""
    last = data.get("cost") or {}
    try:
        then = parse_stamp(last.get("checked") or last.get("time") or "")
    except ValueError:
        then = None
    if then is not None and (host.now() - then).total_seconds() < COST_EVERY_S:
        return
    try:
        items = read_cost_rule(host.fetch(COST_URL))
    except Exception:  # noqa: BLE001 - any failure to read is said as such
        items = None
    now = stamp(host.now())
    if not items:  # a list found but worded otherwise, or without the self-hosted line, IS a change
        journal(host, "cost rule", f"GitHub's page could not be read or its list was not found ({COST_URL})")
        data["cost"] = dict(last, checked=now)
        return
    if last.get("items") and items != last["items"]:
        data["cost_change"] = {"old": last["items"], "old_time": last.get("time"), "new": items, "new_time": now}
        journal(host, "cost rule changed", f"GitHub's list changed since {last.get('time')}")
    data["cost"] = {"items": items, "time": now, "checked": now}


def cost_change_words(c: dict) -> str:
    return (f"GitHub's billing page changed what it says about self-hosted runners: read {c['old_time']}, it said \""
            + COST_LIST_HEAD + " " + " ".join(c["old"]) + f"\"; read {c['new_time']}, it says \"" + COST_LIST_HEAD
            + " " + " ".join(c["new"]) + f"\". Read it yourself before relying on it: {COST_URL}")


# ------------------------------------------------------------------------------------------- state and journal

def state_path(host: Host) -> str:
    return os.path.join(host.state_dir(), "minions.json")


def ensure_state_dir(host: Host) -> str:
    d = host.state_dir()
    home_folder(d)
    if sys.platform != "win32":
        os.chmod(d, 0o700)
    return d


RECORD_COPY = "minions.copy.json"  # R205: the record's second copy, written whole after it at each change
RECORD_ASIDE = re.compile(r"minions(\.copy)?\.json\.unread-\d{8}T\d{6}Z(-\d+)?")  # R205: what restore set aside, never deleted
# R205: the parts of the record this tool reads as objects; a record with one of another kind is not this tool's
RECORD_OBJECTS = ("runners", "setting_up", "moves", "looks", "watch", "gh", "begun", "ask")
RECORD_ENTRIES = ("runners", "setting_up", "moves", "looks")


class RecordNotSaved(OSError):
    """R303: the record, or its second copy, was written whole beside its place and the system refused to put it there.
    What stood there before stands."""

    def __init__(self, path: str, why: str):
        super().__init__(f"{path}: {why}")
        self.path, self.why = path, why


class RecordUnread(Exception):
    """R205 (three answers: read, not there, could not be read): the record is there and could not be read. Nothing decides on it, nothing writes over
    it: the command that meets it stops (record_guard), naming the file and where its read stopped."""

    def __init__(self, path: str, why: str):
        super().__init__(f"{path} ({why})")
        self.path, self.why = path, why


def copy_path(host: Host) -> str:
    return os.path.join(host.state_dir(), RECORD_COPY)


def read_record_file(path: str) -> tuple[dict | None, str | None]:
    """R205: one reader, three answers: (record, None) read; (None, None) not there; (None, why) could not be
    read. `why` says where the read stopped (0 bytes, cut short or not the format at a line and column, not UTF-8 at
    a byte, a part of another kind, cannot be opened), never a value from the file."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return None, None
    except IsADirectoryError:
        return None, "a folder, not a file"
    except OSError as e:
        return None, f"cannot be opened: {e.strerror or type(e).__name__}"
    if not raw:
        return None, "0 bytes"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        return None, f"not UTF-8 text at byte {e.start}"
    try:
        d = json.loads(text)
    except json.JSONDecodeError as e:
        cut = e.pos >= len(text.rstrip(BLANKS)) or e.msg.startswith("Unterminated string")  # it ends inside one
        return None, f"{'cut short' if cut else 'not the format'} at line {e.lineno} column {e.colno}"
    if not isinstance(d, dict):
        return None, "not this tool's record: not an object"
    for k in RECORD_OBJECTS:
        if d.get(k) is not None and not isinstance(d[k], dict):
            return None, f"not this tool's record: its part {k} is not an object"
    for k in RECORD_ENTRIES:
        if any(not isinstance(v, dict) for v in (d.get(k) or {}).values()):
            return None, f"not this tool's record: an entry of its part {k} is not an object"
    return d, None


def load_state(host: Host) -> dict:
    """The record, read whole. Not there: {} (nothing made here yet). There and could not be read: RecordUnread,
    never {} (R205: a damaged record must never read as 'this tool made nothing here')."""
    path = state_path(host)
    d, why = read_record_file(path)
    if why:
        raise RecordUnread(path, why)
    if d is None:
        return {}
    d = _marks_moved(d, _STORED, (C0, C1))
    # R167 (2026-11-24): a runner's folder is its repository's own (setup's rule, and every
    # record the tool writes carries it); a record that lost it (a hand edit) gets it back here, so no road reads
    # processes or paths with an empty folder
    for key in ("runners", "setting_up"):
        for repo, mine in (d.get(key) or {}).items():
            if not mine.get("folder") and re.fullmatch(r"[^/]+/[^/]+", str(repo)):
                mine["folder"] = runner_folder(repo)
    return d


def set_aside(path: str, now: dt.datetime) -> str:
    """R205: a file of the record that could not be read goes to a dated name beside it, never deleted."""
    base = f"{path}.unread-{now.strftime('%Y%m%dT%H%M%SZ')}"
    new, n = base, 1
    while os.path.lexists(new):
        n += 1
        new = f"{base}-{n}"
    os.rename(path, new)
    return new


def save_state(host: Host, data: dict) -> None:
    """minions.json: which repositories, which runners, the last looks. Nothing secret. 0600, written whole.
    Rule 31 (v), 2026-11-24: this is the one writer of minions.json, and it is what makes the fixed
    stored marks safe: every text goes through _marks_moved here, which takes out any mark character a value brought
    with it, so a fixed mark in the file was written by this tool. A second writer would let a value make a command;
    test_rule_31_save_state_is_the_one_writer_of_the_record holds that there is none.
    R205 (an error is never an absence): a record that is there and could not be read is never written over (RecordUnread). The same
    text then goes whole to the second copy, minions.copy.json, after the record: the road back (`restore`) when the
    record is damaged. A copy that could not be read is set aside under a dated name first, never written over.
    R208: written only while this process holds the lock (record_guard); status, when another holds it, saves
    nothing. Called outside any command (the suite's own planting), it takes the lock for this one write. Each write
    goes through a temporary name of this writer's own (its process id and 8 random hex digits)."""
    if not lock_mine():
        if _LOCK["readonly"]:
            return  # R208: status, while another holds the record, saves nothing
        if _GUARD["depth"]:
            raise UnlockedSave("the record was to be written without this tool's lock (R208); nothing was written")
        fd, why = lock_open(host)
        if fd is None:
            raise OSError(f"{lock_path(host)}: {why}")
        lock_wait(fd)
        _LOCK["fd"] = fd
        try:
            return save_state(host, data)
        finally:
            lock_free()
    ensure_state_dir(host)
    path = state_path(host)
    _, why = read_record_file(path)
    if why:
        raise RecordUnread(path, why)
    stored = _marks_moved(step_in_record(data), (C0, C1), _STORED)  # R300
    copy = copy_path(host)
    for target in (path, copy):  # the record first, whole; then its copy, whole
        if target == copy and read_record_file(copy)[1]:
            set_aside(copy, host.now())
        tmp = f"{target}.tmp-{os.getpid()}-{secrets.token_hex(4)}"  # R208: this writer's own
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(stored, f, indent=1, sort_keys=True)
            os.chmod(tmp, 0o600)
            try:
                put_in_place(tmp, target)
            except PermissionError as e:
                raise RecordNotSaved(target, e.strerror or type(e).__name__) from e
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


README_MAKES = ("https://github.com/TheWindstorm/windstorm-repo-minions#what-it-makes-on-a-computer")  # R205
README_MAKES_HEAD = "What it makes on a computer"
def watch_unread() -> str:
    """R205: what the watch does not do for the runners while its record could not be read."""
    return ("While this stands, the watch reads nothing for the runners here: it does not read whether a "
                f"repository is still private, so the job hook here refuses each job once the watch's last read of it "
                f"is {SEEN_PASSES} passes old {HOOK_CAVEAT}; it takes no runner off GitHub when a repository turns "
                "public (the hook refuses those jobs too, with that same exception); and it does not watch memory, disk or battery")


def copy_time(path: str) -> str:
    try:
        return stamp(dt.datetime.fromtimestamp(os.stat(path).st_mtime, dt.timezone.utc))
    except OSError:
        return "a time that could not be read"


def no_road_words(copy: str, cwhy: str | None) -> str:
    """R205: both copies unreadable, or no copy: no road in the tool, said plainly."""
    return (f"its second copy, {copy}, " + (f"could not be read either ({cwhy})" if cwhy else "is not there")
            + ", so this tool cannot tell from this computer what it made here, and it has no road of its own back, "
            "it changes nothing here while this stands. Your way out is by hand: check the README's section "
            f"\"{README_MAKES_HEAD}\" ({README_MAKES}) lists every place this tool makes on a computer, and GitHub lists a "
            "repository's runners in its Settings, under Actions, then Runners")


def no_road_stop(path: str, why: str, copy: str, cwhy: str | None) -> str:
    return f"could not read {path} ({why}): this tool's record of what it made here; {no_road_words(copy, cwhy)}"


def copy_words(host: Host) -> str:
    """R205: the road back, as the copy reads (three answers); the copy's own time, and what is not in it."""
    copy = copy_path(host)
    data, cwhy = read_record_file(copy)
    if data is None:
        return no_road_words(copy, cwhy) + ". "
    return (f"its second copy, {copy}, reads whole; it was written at {copy_time(copy)} (its file's own time), and "
            "anything this tool made here after that time is not in it (a run cut between the two writes leaves it "
            "one change behind). Your next step puts that copy in the record's place and keeps the file that could "
            f"not be read beside it under a dated name, never deleted; then run the same command again: {cmd('restore')}. ")


def record_unread_words(host: Host, path: str, why: str, begun: bool) -> str:
    head = (f"could not read {path} ({why}): this tool's record of what it made here, so nothing is deleted on its "
            "word, nothing is decided or written on it" + (f". It read whole when this command began; the steps before this one are done "
                                     f"(the journal's last step: {last_journal_step(host)}), and nothing more is done"
                                     if begun else ", and nothing was changed"))
    return f"{head}; {copy_words(host)}{watch_unread()}"


def last_watch_said(host: Host) -> str | None:
    """R205: the watch's last line in the journal, which is append-only: read (its text), not
    there or could not be read (None: then the line is said again, never kept back)."""
    try:
        with open(os.path.join(host.state_dir(), "journal.log"), encoding="utf-8", errors="replace") as f:
            said_ = [x.rstrip(BLANKS).split(" ", 1)[1] for x in f if x.split(" ", 2)[1:2] == ["watch"]]
    except (OSError, IndexError):
        return None
    return said_[-1] if said_ else None


def record_stop(host: Host, out, path: str, why: str, command: str, begun: bool) -> int:
    rep = Report(out)
    if command == "watch":
        # The watch's line is said when the state begins and when it changes, never at each pass without end.
        detail = f"its record could not be read: {path} ({why})"
        if last_watch_said(host) == plain(f"watch {detail}")[0]:
            return EXIT_OK
        try:
            journal(host, "watch", detail)
        except OSError:
            pass  # a journal that cannot be written: the line is said here, and again at the next pass
    rep.stop(record_unread_words(host, path, why, begun))
    return rep.code()


def record_unsaved_words(host: Host, e: RecordNotSaved) -> str:
    """R303: a save that was refused. What refused it is not known (a program that has the file open, a file marked
    read-only, a right that is missing all answer the same), so none is named as the cause. What this run had begun by
    then is its own journal's, each step written there before it ran: the next run goes on from what it finds."""
    what = "this tool's record" if e.path == state_path(host) else "the second copy of this tool's record"
    steps = getattr(host, "own_steps", [])
    done = (f"By then this run had begun {len(steps)} step(s), and what they made stands: {'; '.join(steps)}" if steps else
            "By then this run had begun no step of its own")
    return (f"{what}, {e.path}, could not be saved: the system refused to put the new one in its place ({e.why}). What "
            f"stood there before stands. {done}. Your next step: see that this file is not marked read-only and that you "
            "may write it, then run the same command again: it goes on from what it finds")


_GUARD = {"depth": 0}
# R208: one lock per home. A command that changes the record holds it from its first read to its end (record_guard);
# nothing is decided by what stands in the lock file (on Windows a note of who holds it, note_write): the kernel holds the lock and lets it go when its
# process ends. R297: two such files. `turn` is one command at a time, from its start to its end; `lock` is who may
# write the record. A command takes turn, then lock. The watch's own pass takes lock alone, so a command that waits
# for a pass it started lets lock go, keeps turn, writes nothing, and takes lock back (lock_hand, lock_back). v0.1.4
# and before know `lock` only: one of those run by hand in that moment can run between, and nothing is lost by it.
LOCK_NAME = "minions.lock"
TURN_NAME = "minions.turn"
LEND_NAME = "minions.lend"  # a socket v0.1.4 and before made there for such a pass: taken away when one is left
LOCK_WAIT_S = 60  # a command run by hand waits this long for another of this tool's commands to end
LOCK_SAY_AFTER_S = 3  # and says what it waits for after this long
LOCK_POLL_S = 0.25
LOCK_LIST_READS, LOCK_LIST_S = 5, 0.5  # R229: reads of the kernel's list of locks before "could not name" is said
_LOCK = {"fd": None, "turn": None, "handed": False, "readonly": False, "held_by": "", "made": (), "made_dir": False, "dir": ""}


def lock_path(host: Host) -> str:
    return os.path.join(host.state_dir(), LOCK_NAME)


def lock_mine() -> bool:
    return _LOCK["fd"] is not None and not _LOCK["handed"]


def lock_open(host: Host, name: str = LOCK_NAME) -> tuple[int | None, str | None]:
    """R208: the lock file, opened once and never followed: (fd, None), or (None, why the lock could not be asked).
    The same fd is held while waiting, so a home removed meanwhile is never made again by the waiter."""
    _LOCK["dir"] = host.state_dir()
    path = os.path.join(_LOCK["dir"], name)
    made_dir = not os.path.isdir(_LOCK["dir"])
    try:
        ensure_state_dir(host)
    except OSError as e:
        return None, f"its folder cannot be made: {e.strerror or type(e).__name__}"
    flags = os.O_RDWR | getattr(os, "O_NONBLOCK", 0)
    try:
        try:
            fd = open_no_link(path, flags | os.O_CREAT | os.O_EXCL)
            _LOCK["made"] += (name,)  # taken away again if nothing else is made
            _LOCK["made_dir"] = _LOCK["made_dir"] or made_dir
        except FileExistsError:
            fd = open_no_link(path, flags)
    except OSError as e:
        return None, ("a link, not a file" if e.errno == errno.ELOOP else "a folder, not a file"
                      if e.errno == errno.EISDIR else f"cannot be opened: {e.strerror or type(e).__name__}")
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        return None, "not a plain file"
    return fd, None


def lock_try(fd: int) -> tuple[str, str]:
    """R208: three answers: ("taken", ""), ("held", ""), ("unasked", why)."""
    try:
        if fcntl is None:  # Windows: the file's first byte, held until the file is closed or the process ends
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return "taken", ""
    except (BlockingIOError, PermissionError) if fcntl is None else BlockingIOError:
        return "held", ""
    except OSError as e:
        return "unasked", f"the lock could not be asked: {e.strerror or type(e).__name__}"


def lock_let(fd: int) -> None:
    """The lock let go with its file still open, so that the same file is asked again."""
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return
    os.lseek(fd, 0, os.SEEK_SET)
    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


def lock_wait(fd: int) -> None:
    """The lock taken, however long it takes."""
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return
    answer, why = lock_try(fd)
    while answer == "held":
        time.sleep(LOCK_POLL_S)
        answer, why = lock_try(fd)
    if answer == "unasked":
        raise OSError(errno.ENOLCK, why)


def lock_same(fd: int, path: str) -> bool:
    """R208: the file locked is still the file at that path."""
    try:
        a, b = os.fstat(fd), os.stat(path, follow_symlinks=False)
    except OSError:
        return False
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def process_start(pid: int) -> int | None:
    """Windows: the time that process began, as the system keeps it, while it runs; None when it has ended or could not
    be asked. Its number alone names nobody: Windows gives a number out again."""
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    h = ctypes.c_void_p(k.OpenProcess(0x1000, False, pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        code, times = ctypes.c_ulong(), [ctypes.c_uint64() for _ in range(4)]
        if not (k.GetExitCodeProcess(h, ctypes.byref(code)) and k.GetProcessTimes(h, *map(ctypes.byref, times))):
            return None
        return times[0].value if code.value == 259 else None  # STILL_ACTIVE
    finally:
        k.CloseHandle(h)


def note_write(fd: int, command: str) -> None:
    """Windows gives no list of who holds a lock, so a command that holds one says so in that file, from its second byte
    on (the first is the lock's): its number, the time it began, its name. Nothing is decided by it: held or free is the
    system's own answer, and the note only names. "" takes it out again, before the lock is let go."""
    if fcntl is not None:
        return
    try:
        text = f"{os.getpid()} {process_start(os.getpid())} {command}\n".encode() if command else b""
        os.lseek(fd, 1, os.SEEK_SET)
        os.write(fd, text)
        os.ftruncate(fd, 1 + len(text))
    except OSError:
        pass


def note_read(fd: int) -> tuple[int | None, str]:
    """The holder that the note names, only while that very process still runs: one that was ended left its note."""
    try:
        os.lseek(fd, 1, os.SEEK_SET)
        m = re.fullmatch(rb"([0-9]{1,10}) ([0-9]{1,20}) ([a-z-]{1,40})\n", os.read(fd, 200))
        if m and process_start(int(m[1])) == int(m[2]):
            return int(m[1]), m[3].decode() if m[3].decode() in COMMANDS else ""
    except OSError:
        pass
    return None, ""


def lock_holder(fd: int) -> tuple[int | None, str]:
    """R208: who holds the lock, as the kernel says: a FLOCK line of /proc/locks on this file's inode number, kept only
    when that process's own descriptor of this very file holds it (its /proc/PID/fd read by stat: device and inode
    as stat gives them; that descriptor's fdinfo carries the FLOCK line). No device number of /proc/locks is compared: on btrfs it is not the one stat gives. Its
    command: the first word of its own argument list that is one of this tool's commands (never an argument).
    (None, "") when it cannot be named. The name is only said, and counted: a command says at its end how many passes
    its hold made the watch skip by the passes that named it (my_hold_skipped). R229: the list, read while
    other locks come and go, can miss a lock that is held; it is read again, LOCK_LIST_READS times at most
    and not after LOCK_LIST_S seconds. Windows keeps no such list: there the holder's own note names it (note_read)."""
    if fcntl is None:
        return note_read(fd)
    pid, end = None, time.monotonic() + LOCK_LIST_S
    try:
        st = os.fstat(fd)
        for _ in range(LOCK_LIST_READS):
            with open("/proc/locks", encoding="ascii", errors="replace") as f:
                pids = [int(x[4]) for x in (line.split() for line in f)
                        if len(x) > 5 and x[1] == "FLOCK" and x[4].isdigit() and x[5].rsplit(":", 1)[-1] == str(st.st_ino)]
            pid = next((p for p in dict.fromkeys(pids) if p != os.getpid() and holds_open(p, st)), None)
            if pid or time.monotonic() > end:
                break
    except (OSError, ValueError):
        return None, ""
    name = ""
    if pid:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                argv = [w.decode("utf-8", "replace") for w in f.read().split(b"\0")]
            name = next((w for w in argv[1:] if w in COMMANDS), "")
        except OSError:
            pass
    return pid, name


def holds_open(pid: int, st: os.stat_result) -> bool:
    """R208: the process holds THIS file's lock: one of its own descriptors is this
    file (device and inode as stat gives them) and that descriptor's /proc/PID/fdinfo carries a FLOCK line. A process
    that only has the file open (another command waiting at it) is never named, whatever else it holds."""
    try:
        for n in os.listdir(f"/proc/{pid}/fd"):
            try:
                o = os.stat(f"/proc/{pid}/fd/{n}")
                if (o.st_dev, o.st_ino) != (st.st_dev, st.st_ino):
                    continue
                with open(f"/proc/{pid}/fdinfo/{n}", encoding="ascii", errors="replace") as f:
                    if any(line.startswith("lock:") and " FLOCK " in line for line in f):
                        return True
            except OSError:
                continue
    except OSError:
        pass
    return False


UNNAMED = "another process, which this tool could not name"


def holder_words(fd: int) -> str:
    pid, name = lock_holder(fd)
    if pid is None:
        return UNNAMED
    return f"this tool's {name}, process {pid}" if name else f"process {pid}"


def lock_free() -> None:
    """R208: the lock let go. The lock files this command made, in a folder that holds nothing else at its end, are
    taken away first, still held (and the folder, when this command made it): a stop before the first write leaves
    nothing on a fresh home. A command waiting on one then finds the file gone and starts over (lock_take)."""
    held = {LOCK_NAME: _LOCK["fd"] if lock_mine() else None, TURN_NAME: _LOCK["turn"]}
    if _LOCK["handed"] or (_LOCK["made"] and all(held[n] is not None for n in _LOCK["made"])):
        d = _LOCK["dir"]  # R297: handed at the end: an older copy's uninstall, which does not know turn, left it alone there
        try:
            names = os.listdir(d)
            if names and all(held.get(n) is not None and lock_same(held[n], os.path.join(d, n)) for n in names):
                for n in sorted(names):  # lock, then turn: a command waiting at turn meets both gone
                    os.unlink(os.path.join(d, n))
                if _LOCK["made_dir"] or _LOCK["handed"]:
                    os.rmdir(d)
        except OSError:
            pass
    for fd in (_LOCK["fd"] if lock_mine() else None, _LOCK["turn"]):
        if fd is not None:
            note_write(fd, "")
    for fd in (_LOCK["fd"], _LOCK["turn"]):
        if fd is not None:
            os.close(fd)
    _LOCK.update(fd=None, turn=None, handed=False, readonly=False, held_by="", made=(), made_dir=False)


def own_watch_pass() -> bool:
    """R297: this process is a pass of the watch's own service, as the kernel names its control group. Only that pass
    takes the lock without the turn; a watch started by hand takes both, as any command does, and never waits."""
    try:
        with open("/proc/self/cgroup", encoding="utf-8", errors="replace") as f:
            return any(line.rstrip("\n").endswith(f"/{WATCH_UNIT}.service") for line in f)
    except OSError:
        return False


def lock_hand(host: Host) -> None:
    """R297: the watch pass this command starts and waits for writes the record itself, so this command lets the lock
    go for it and keeps its turn: no other command of this version starts meanwhile. From here to lock_back this
    command writes nothing in the record (lock_mine says no, and save_state refuses)."""
    if lock_mine():
        note_write(_LOCK["fd"], "")
        lock_let(_LOCK["fd"])
        _LOCK["handed"] = True


LOCK_GONE = "its folder was removed"


def lock_back(host: Host) -> str:
    """R297: the lock taken back after that pass ended, on the very file let go: "" when it is this command's again,
    else why not. Nothing is made here: a file or a folder that went meanwhile stays gone."""
    if not _LOCK["handed"]:
        return ""
    fd = _LOCK["fd"]
    answer, why = lock_try(fd)
    for _ in range(int(LOCK_WAIT_S / LOCK_POLL_S)):
        if answer != "held":
            break
        host.sleep(LOCK_POLL_S)
        answer, why = lock_try(fd)
    if answer == "held":
        return f"it is held by {holder_words(fd)}, which did not end within {LOCK_WAIT_S} seconds"
    if answer == "unasked":
        return why
    if not lock_same(fd, lock_path(host)):
        lock_let(fd)
        return LOCK_GONE
    _LOCK["handed"] = False
    return ""


def held_passes(host: Host) -> int:
    """R208: the watch's passes skipped since its last pass that read (the journal is append-only: the held lines
    after the last "watch" line)."""
    n = 0
    try:
        with open(os.path.join(host.state_dir(), "journal.log"), encoding="utf-8", errors="replace") as f:
            for line in f:
                word = line.split(" ", 2)[1:2]
                n = 0 if word == ["watch"] else n + 1 if word == ["watch-held"] else n
    except OSError:
        return 0
    return n


def held_after(host: Host, step: str) -> bool:
    """R208: a skipped pass journaled after this command's own step (the journal's last line of that step)."""
    seen = False
    try:
        with open(os.path.join(host.state_dir(), "journal.log"), encoding="utf-8", errors="replace") as f:
            for line in f:
                rest = line.split(" ", 1)[1:2]
                seen = False if rest and rest[0].rstrip(BLANKS) == step else (
                    seen or line.split(" ", 2)[1:2] == ["watch-held"])
    except OSError:
        return False
    return seen


def journal_size(host: Host) -> int:
    try:
        return os.path.getsize(os.path.join(host.state_dir(), "journal.log"))
    except OSError:
        return 0


def my_hold_skipped(host: Host, since: int) -> tuple[int, int]:
    """R208: the watch's passes this command's own hold made it skip: the skipped-pass lines
    journaled after `since` (the journal's size when this command began) that name this process as the holder.
    R229: and those after `since` that could name no holder, which may be this command's."""
    mine, none = (f"{who} holds this tool's record".encode() for who in (f"process {os.getpid()}", UNNAMED))
    try:
        with open(os.path.join(host.state_dir(), "journal.log"), "rb") as f:
            f.seek(since)
            held = [b for b in f if b" watch-held " in b]
    except OSError:
        return 0, 0
    return sum(mine in b for b in held), sum(none in b for b in held)


def say_my_hold_skipped(host: Host, out, since: int) -> None:
    n, unnamed = my_hold_skipped(host, since)
    if not n and not unnamed:
        return
    Report(out).warn(
        (f"while this command held this tool's record, the watch skipped {n} of its passes (the journal names each)"
         + (f", and {unnamed} more while it ran whose holder it could not name" if unnamed else "") if n else
         f"while this command ran, the watch skipped {unnamed} of its passes whose holder it could not name")
        + (f"; at {SEEN_PASSES} in a row it ended failed, and meanwhile the job hook here refused a job "
           f"{HOOK_CAVEAT} once the watch's last read of its repository was {SEEN_PASSES} passes old ({cmd('status')} names any job it "
           "refused, to run again)" if n + unnamed >= SEEN_PASSES else "")
        + ". Nothing else is for you to do: the watch's next pass reads again by itself")


def last_whole_pass(host: Host) -> str:
    d, _ = read_record_file(state_path(host))
    return str(((d or {}).get("watch") or {}).get("time") or "") or "none yet"


def watch_held(host: Host, out, fd: int) -> int:
    """R208: the watch never waits. This pass is skipped, and its journal line says so; a
    watch with no whole pass for SEEN_PASSES passes in a row ends failed and says why, as a blind pass does."""
    who = holder_words(fd)
    rep = Report(out)
    try:
        journal(host, "watch-held", f"this pass skipped: {who} holds this tool's record")
    except OSError:
        pass
    n = held_passes(host)
    if n >= SEEN_PASSES:
        write_holds(host, None, "lock", f"Held by {who}, for {n} passes in a row, since {last_whole_pass(host)}.")
        rep.stop(f"the watch has had no whole pass for {n} passes in a row, since its last at {last_whole_pass(host)}: "
                 f"each found this tool's record held by another of its commands, now {who}, so it read nothing for "
                 f"the runners here. While this stands, the job hook here refuses each job once the watch's last read "
                 f"of its repository is {SEEN_PASSES} passes old {HOOK_CAVEAT}, and no runner is taken off GitHub when "
                 "a repository turns public. Your way out: let that command end, or end it in the terminal where it "
                 "runs; the next pass reads again by itself")
    else:
        rep.ok(f"this pass is skipped: {who} holds this tool's record ({n} in a row; at {SEEN_PASSES} the watch ends "
               "failed)")
    return rep.code()


def lock_take(host: Host, out, command: str, again: int = 0) -> int | None:
    """R208: None when this command may go on (the lock is its own, or status reads on and saves nothing); otherwise
    the exit code of a command that changed nothing. R297: the turn first, then the lock, one bound for both waits."""
    _LOCK.update(made=(), made_dir=False)
    rep = Report(out)
    waits, waited, holder = iter(range(int(LOCK_WAIT_S / LOCK_POLL_S))), False, ""
    for name, key in ((TURN_NAME, "turn"), (LOCK_NAME, "fd")):
        if name == TURN_NAME and command == "watch" and own_watch_pass():
            continue
        path = os.path.join(host.state_dir(), name)
        fd, why = lock_open(host, name)
        if fd is None:
            return lock_unasked(out, path, why)
        answer, why = lock_try(fd)
        if answer == "held" and command == "watch":
            try:
                return watch_held(host, out, fd)
            finally:
                os.close(fd)
        if answer == "held" and command == "status":  # Never waits; its one save, none
            by = holder_words(fd)
            os.close(fd)
            lock_free()
            _LOCK.update(readonly=True, held_by=by)
            return None
        while answer == "held":
            i = next(waits, None)
            if i is None:
                break
            holder = lock_holder(fd)[1] or holder
            if i == int(LOCK_SAY_AFTER_S / LOCK_POLL_S):
                say_lines(f"waiting this tool's record is held by {holder_words(fd)}: this command waits up to "
                          f"{LOCK_WAIT_S} seconds for it to end, and changes nothing until then", out)
            waited = True
            host.sleep(LOCK_POLL_S)
            answer, why = lock_try(fd)
        if answer == "held":
            rep.stop(f"this tool's record is held by {holder_words(fd)}, which did not end within {LOCK_WAIT_S} "
                     "seconds: nothing was changed here. Your next step: let that command end, or end it in the "
                     "terminal where it runs, then run the same command again")
            os.close(fd)
            return rep.code()
        if answer == "unasked":
            os.close(fd)
            return lock_unasked(out, path, why)
        if not lock_same(fd, path):
            os.close(fd)  # closed is let go
            if waited and holder not in ("", "uninstall") and again < 3:
                # the holder made nothing and took its own new lock files away as it ended: start over
                lock_free()
                return lock_take(host, out, command, again + 1)
            rep.stop(f"this tool's folder, {host.state_dir()}, was removed " + ("while this command waited for it "
                     "(uninstall removes it)" if waited else "as this command began") + ": nothing was made or changed "
                     "here. Your next step, if you want this tool here again: run the same command again")
            return rep.code()
        _LOCK[key] = fd
        note_write(fd, command)
    lock_leftovers(host)
    return None


def lock_leftovers(host: Host) -> None:
    """R208: what a writer killed part-way leaves, taken away by the next command that takes
    the lock, since no writer can be at work while it holds it: a temporary name of the record or its copy (never read
    as the record), and the socket v0.1.4 and before made for a pass. Only those exact names, only a plain file or a socket, never followed."""
    d = host.state_dir()
    try:
        names = os.listdir(d)
    except OSError:
        return
    for n in names:
        p = os.path.join(d, n)
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if (re.fullmatch(r"minions(\.copy)?\.json\.tmp(-\d+-[0-9a-f]{8})?", n) and stat.S_ISREG(st.st_mode)) or (
                n == LEND_NAME and stat.S_ISSOCK(st.st_mode)):
            try:
                os.unlink(p)
            except OSError:
                pass


def aside_step(path: str) -> str:
    """R208: the step that sets a path of this tool's folder aside under a dated name, never deleted:
    a name free when printed; -T: never moved INTO a folder that stands at that name; -n: never over one that
    appeared since (coreutils 9.2 on: it then says so and ends nonzero; before 9.2 it skips silently, and this
    tool's stop comes again with a new name). R200: a path no printed line may carry gets words only.
    Windows has no mv: ren takes a new name and no path, in PowerShell and in cmd alike, and refuses a name that is
    taken, a folder's too. PowerShell's ren reads [ and ] as a pattern, so a path that holds one gets Rename-Item."""
    kept = f"{path}.kept-{stamp_now()}"
    n = 1
    while os.path.lexists(kept):
        n += 1
        kept = f"{path}.kept-{stamp_now()}-{n}"
    if no_command_word(path):
        return (f"set {path} aside by hand under a dated name such as {os.path.basename(kept)}, never deleted (its "
                "path holds a character no printed command of this tool carries)")
    here, there, name = shell_word(path), shell_word(kept), os.path.basename(kept)
    if os.name == "nt":
        step = cmd(f"ren {here} {name}")
        if re.search(r"[\[\]$`%]", path):
            here = "'" + path.replace("'", "''") + "'"
            step = cmd(f"Rename-Item -LiteralPath {here} -NewName {name}")
        return f"sets that path aside under a dated name, never deleted: {step}"
    return f"sets that path aside under a dated name, never deleted: {cmd(f'mv -n -T -- {here} {there}')}"


def lock_unasked(out, path: str, why: str) -> int:
    rep = Report(out)
    head = (f"could not ask for this tool's lock, {path} ({why}): a command that changes this tool's record runs "
            "only while it holds that lock, so nothing was changed here. ")
    if why.startswith("its folder cannot be made"):  # Nothing stands at the path to set aside
        folder = os.path.dirname(path)
        rep.stop(head + f"Your next step: make {os.path.dirname(folder)} a folder you can write to (this tool makes "
                 f"{os.path.basename(folder)} in it, as you), then run the same command again")
    else:
        rep.stop(head + f"Your next step {aside_step(path)}, then run the same command again")
    return rep.code()


def stamp_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


class AskedOutside(Exception):
    """R208: a wait for a person was answered with the lock let go; the command runs again from its
    first line under a lock taken afresh, with that answer kept."""


class UnlockedSave(RuntimeError):
    """R208: a save without the lock, which this tool never makes; said as a stop, never a traceback."""


ASK_ROUNDS = 5  # a command whose lines change under the person this many times in a row stops, having changed nothing
_ASKED = {"answers": {}, "last": None, "quiet": None, "admin": None}  # R265: "open", "no terminal" or None
# R274: what this command writes on this computer before a stop that says nothing was made or touched: the folder where
# check_gh_road kept gh's place in this tool's record, and the record look marks as it ends (stopped too, R165)
_WROTE = {"place": "", "look": ""}


def record_only() -> str:
    """R274: "" where this command leaves this computer as it found it; otherwise " but this tool's own record in
    FOLDER, which ...", the one thing it wrote here, said where a stop would say nothing was made or touched. gh's place
    is written before the stop ("now keeps"); look's mark is written after it, as look ends, so it is said as to come
    ("is to keep"), never as done."""
    keeps = ["now keeps where gh saves its login"] if _WROTE["place"] else []
    there = there_or_why(_WROTE["look"], follow=True)[0] if _WROTE["look"] else False
    if there:  # look writes it as it ends wherever it is there (R165)
        keeps.append("is to keep that this look stopped, so setup asks for a new look")
    elif there is None:  # row R324: words only; look says it as it ends
        keeps.append("could not be read, so whether it keeps that this look stopped is not known")
    folder = _WROTE["place"] or os.path.dirname(_WROTE["look"])
    return f" but this tool's own record in {folder}, which {' and '.join(keeps)}" if keeps else ""


def made_nothing() -> str:
    """R274: the stop's sentence on what this tool made, true with this tool's record and without it."""
    but = record_only()
    return (f"This tool made nothing on GitHub, and nothing on this computer{but}." if but else
            "This tool made nothing, on this computer or on GitHub.")


def nothing_changed(where: str = "") -> str:
    """R274: "Nothing was changed" (with `where`), and what this command wrote here where it wrote something."""
    but = record_only()
    return f"Nothing was changed{where}{',' if but and where else ''}{but}"


class Quiet:
    """R208: a round after an answer prints nothing until it comes back to the wait that was
    answered (what it printed before that is what the person has read already); then it prints on as usual. A round
    that does not come back to it, or comes to another wait first, prints all it held, under a line saying why."""

    def __init__(self, real):
        self.real, self.buf, self.on = real, [], True

    def write(self, text: str) -> int:
        if self.on:
            self.buf.append(text)
        else:
            self.real.write(text)
        return len(text)

    def flush(self) -> None:
        if not self.on:
            self.real.flush()

    def settle(self, keep: bool, head: str = "") -> None:
        if not self.on:
            return
        self.on = False
        if keep:
            if head:
                say_lines(head, self.real)
            try:
                self.real.write("".join(self.buf))
                self.real.flush()
            except OSError as e:  # R252: the reader stopped; the command goes on to its own code
                if not reader_stopped(e):
                    raise
                quiet_stream(self.real)
        self.buf = []

    def __getattr__(self, name):
        return getattr(self.real, name)


def outside_hold(key: tuple, ask, none_read=None):
    """R208: every wait for a person runs with this tool's lock let go, so a prompt left open never
    holds the watch. The answer is kept for this command; the command then runs again from its first line, under a
    lock taken afresh, so it decides on the record as it reads after the answer, never on a copy from before it. An
    answer is used again only at the same wait with the same words shown; words that changed are asked again.
    R216: `none_read(answer)` says the wait ended with no answer read (input closed, no key): then no line says an
    answer came, and the caller's stop is the next line."""
    a = _ASKED
    if key in a["answers"]:
        got = a["answers"][key]
        if key == a["last"] and a["quiet"] is not None and a["quiet"].on:
            a["quiet"].settle(keep=False)
            if none_read is None or not none_read(got):
                say_lines("ok after your answer this command took this tool's lock again and read its record "
                          "afresh: what you were shown reads the same, so it goes on", a["quiet"].real)
        return got
    if a["quiet"] is not None and a["quiet"].on:
        a["quiet"].settle(keep=True, head="warn after your answer this command read this tool's record afresh, and "
                          "what you are to read has changed meanwhile (another of its commands ran): read it again below")
    if _LOCK["fd"] is None:
        return ask()
    lock_free()
    a["answers"][key] = ask()
    a["last"] = key
    raise AskedOutside()


def last_wait(text: str, ask):
    """R208: a wait after this command's last change to the record (uninstall's typed word for the
    person's own record): the lock is let go first, and nothing after it writes the record (UnlockedSave)."""
    if _LOCK["fd"] is not None:
        lock_free()
    return ask(text)


def record_guard(fn=None, *, read: bool = True):
    """R205 (three answers): every command that decides on the record reads it first, with three answers. Could
    not be read: it stops before it changes anything, naming the file and why, with the one next step; a read that
    fails later in the same run stops there, at the read. Commands called inside a command are its own steps.
    R208: before that first read, the lock (lock_take), held to the command's end and freed here."""
    if fn is None:
        return functools.partial(record_guard, read=read)

    @functools.wraps(fn)
    def guarded(*a, **kw):
        if _GUARD["depth"]:
            return fn(*a, **kw)
        host = kw["host"] = kw.get("host") or Host()
        real = kw.get("out") or sys.stdout
        _GUARD["depth"] += 1
        _ASKED.update(answers={}, last=None, quiet=None, admin=None)
        _WROTE.update(place="", look="")  # R274: each command's own
        since = journal_size(host) if fn.__name__ != "watch" else None  # R208 (o, 3): what this hold made skipped
        if fn.__name__ == "watch" and read and there_or_why(state_path(host))[0] is False:  # row R324
            _GUARD["depth"] -= 1
            write_holds(host, None, "record", f"{state_path(host)} is not there.")
            return watch_no_record(host, real)
        try:
            for _ in range(ASK_ROUNDS):
                try:
                    code = lock_take(host, real, fn.__name__)
                    if code is not None:
                        return code
                    path = state_path(host)
                    if read and there_or_why(path)[0] is False:  # an unread record is said by its own read below, never as gone
                        copy, copy_why = there_or_why(copy_path(host))
                        if copy:
                            return copy_only_stop(host, real, path)  # R205: the record gone and its copy there is never a fresh home
                        if copy is None:
                            rep = Report(real)
                            rep.stop(f"this tool's record, {path}, is not there, and whether its second copy, {copy_path(host)}, "
                                     f"is there could not be read ({copy_why}). {nothing_changed()}. Run the same command again")
                            return rep.code()
                    _, why = read_record_file(path) if read else (None, None)
                    if why:
                        if fn.__name__ == "watch":
                            write_holds(host, None, "record", f"{path}: {why}")
                        return record_stop(host, real, path, why, fn.__name__, begun=False)
                    steps_afresh()  # R300
                    if read:
                        rep = Report(real)
                        if earlier_step(host, fn.__name__, rep):
                            return rep.code()
                    try:
                        code = fn(*a, **kw)
                    except StillAtWork:
                        code = EXIT_STOP
                    if (_STEP["late"] or {}).get("cut"):  # R300: the person's Ctrl-C, said by main
                        raise _STEP["late"]["cut"]
                    if _STEP["late"]:  # R300: the one place it is said, and always the last line
                        rep = Report(kw.get("out") or real)
                        if _STEP["late"]["call"] is not None:
                            _STEP["late"]["call"].told = True  # this line names that step itself (R267)
                        rep.stop(step_stop(_STEP["late"]))
                        return rep.code()
                    return code
                except AskedOutside:
                    lock_free()
                    _ASKED["quiet"] = kw["out"] = Quiet(real)  # R208 (k): the next round, afresh
                except RecordUnread as e:
                    return record_stop(host, real, e.path, e.why, fn.__name__, begun=True)
                except RecordNotSaved as e:
                    rep = Report(real)
                    rep.stop(record_unsaved_words(host, e))
                    return rep.code()
                except UnlockedSave:
                    rep = Report(real)
                    rep.stop(f"this tool's {fn.__name__} was about to write its record without holding its lock, which "
                             "it never does, so it wrote nothing more and stopped here. This is a fault of this tool; "
                             "your next step: run the same command again, and status says where things stand")
                    return rep.code()
            rep = Report(real)
            rep.stop(f"what you were to read changed {ASK_ROUNDS} times while you answered (other commands of this tool "
                     "kept changing its record), so nothing more was changed here. Your next step: let them end, then "
                     "run the same command again")
            return rep.code()
        finally:
            if _ASKED["quiet"] is not None:
                _ASKED["quiet"].settle(keep=True, head="warn after your answer this command read this tool's record "
                                       "afresh and did not come back to the same question: what it did is below")
            _ASKED.update(answers={}, last=None, quiet=None, admin=None)
            steps_afresh()
            _GUARD["depth"] -= 1
            lock_free()
            if since is not None:
                try:
                    say_my_hold_skipped(host, real, since)
                except Exception:  # noqa: BLE001  a line about the watch never turns a command's end into a traceback
                    pass
    return guarded


def copy_only_stop(host: Host, out, path: str) -> int:
    """R205: the record is not there and the tool's own second copy is, so
    it was removed while this tool's parts stay here: no command by hand reads the home as one where the tool made
    nothing. It stops before it changes or asks anything, as the watch does: the copy reads whole, the step is
    restore; the copy is there and could not be read, no road. Nothing is read beyond the two files."""
    copy = copy_path(host)
    rep = Report(out)
    head = (f"this tool's record, {path}, is not there, but its second copy, {copy}, is: the record was removed "
            "while this tool's parts stay here, so this command does not read this computer as one where this tool "
            "made nothing; it changed nothing here and asked GitHub nothing. ")
    data, cwhy = read_record_file(copy)
    if data is None:
        rep.stop(head + "And " + no_road_words(copy, cwhy))
    else:
        rep.stop(head + f"The copy reads whole; it was written at {copy_time(copy)} (its file's own time), and anything "
                 "this tool made here after that time is not in it. Your next step puts that copy in the record's "
                 f"place: {cmd('restore')}; then run the same command again")
    return rep.code()


def watch_no_record(host: Host, out) -> int:
    """The watch runs only after a setup made this tool's record, so a record that is not there
    (it or its whole folder removed by hand or by another program) is never a fresh home to the watch. It makes
    nothing (no folder, no lock file, no record) and changes nothing, says so at each pass, and the timer fires again."""
    path, copy = state_path(host), copy_path(host)
    rep = Report(out)
    head = (f"this tool's record, {path}, is not there" + ("" if os.path.isdir(host.state_dir()) else
            f", nor its folder {host.state_dir()}") + ": the watch runs only after a setup made it, so it was removed "
            "while this tool's runner and watch stay installed here. The watch made nothing and changed nothing; ")
    data, cwhy = read_record_file(copy)
    if data is None:
        rep.stop(head + no_road_words(copy, cwhy))
    else:
        rep.stop(head + f"its second copy, {copy}, reads whole; it was written at {copy_time(copy)} (its file's own "
                 "time), and anything this tool made here after that time is not in it. Your next step puts that copy "
                 f"in the record's place: {cmd('restore')}")
    return rep.code()


NOT_SET_UP_HERE = ("this version sets up Linux with systemd, and Windows 11; macOS comes in a later version. It set up nothing on "
                   "this computer. Nothing was changed. What you need: a computer you own, running Linux with systemd, or Windows 11")


def not_set_up_stop(host: Host, out) -> int | None:
    """R271, R299: the stop of every command where this version sets nothing up, before anything is read, asked or
    made: no program run, no lock, no line in the journal. None where the command goes on. On a Linux whose PATH holds no
    systemctl, what this tool did set up there (its record or that record's copy says so, or cannot be read; or the copy
    of the tool is there) keeps the command's own road: "set up nothing" would not be true."""
    if host.system() == "Windows":  # G8.59: there main() stops the commands that are not there yet, each by its name
        return None
    if host.system() == "Linux":
        if host.which("systemctl") or host.there(TOOL_COPY) is not False:
            return None
        for path in (state_path(host), copy_path(host)):
            data, why = read_record_file(path)
            if why or any((data or {}).get(k) for k in ("runners", "setting_up", "watch", "runner_user_made", "begun")):
                return None
    rep = Report(out)
    rep.stop(NOT_SET_UP_HERE)
    return rep.code()


def where_set_up(fn):
    """R271: the command stops first on a computer this version sets nothing up on (see not_set_up_stop)."""
    @functools.wraps(fn)
    def first(*a, **kw):
        if not _GUARD["depth"]:
            kw["host"] = kw.get("host") or Host()
            code = not_set_up_stop(kw["host"], kw.get("out") or sys.stdout)
            if code is not None:
                return code
        return fn(*a, **kw)
    return first


@record_guard(read=False)
def restore(host: Host | None = None, out=None) -> int:
    """R205: one name, one job. The record's second copy goes in the record's place; the
    record that could not be read is set aside beside it under a dated name, never deleted. It says what it does
    before it acts, and what it did."""
    host = host or Host()
    rep = Report(out)
    path, copy = state_path(host), copy_path(host)
    _, why = read_record_file(path)
    gone = why is None and not os.path.lexists(path)
    data, cwhy = read_record_file(copy)
    if gone and data is None and cwhy is not None:  # R205: the record gone and a copy there that could not be read
        rep.stop(f"{path} is not there: this tool's record of what it made here; " + no_road_words(copy, cwhy))
        return rep.code()
    if why is None and not (gone and data is not None):
        rep.ok((f"{path} reads whole" if not gone else f"{path} is not there, nor a copy of it, so this tool made "
                "nothing here yet") + ": nothing to restore, and nothing was changed")
        return rep.code()
    if data is None:
        rep.stop(no_road_stop(path, why, copy, cwhy))
        return rep.code()
    when = copy_time(copy)
    if gone:  # The record removed, its copy whole: the copy goes back, nothing to set aside
        rep.ok(f"{path} is not there. Its second copy, {copy}, reads whole and was written at {when} (its file's own "
               "time): anything this tool made here after that time is not in it. It goes in the record's place now")
        aside = ""
        journal(host, "restore", f"{path} was not there; the copy written at {when} put in its place")
    else:
        rep.ok(f"{path} could not be read ({why}). Its second copy, {copy}, reads whole and was written at {when} (its "
               "file's own time): anything this tool made here after that time is not in it. It goes in the record's "
               "place now; the file that could not be read is kept beside it under a dated name, never deleted")
        aside = set_aside(path, host.now())
        journal(host, "restore", f"{path} set aside as {aside}; the copy written at {when} put in its place")
    save_state(host, _marks_moved(data, _STORED, (C0, C1)))
    back, bwhy = read_record_file(path)
    if back != data:
        rep.stop(f"the copy was written to {path}, but it does not read back as the copy ({bwhy or 'not the same'})"
                 + (f"; the file that could not be read is kept as {aside}" if aside else "")
                 + f". Run {cmd('restore')} again")
        return rep.code()
    rep.ok(f"the copy of {when} is in the record's place, read back whole. "
           + (f"The file that could not be read is kept as {aside}: it is yours to read or delete, and uninstall "
              "keeps it. " if aside else "")
           + "Your next step: run the command that stopped again")
    return rep.code()


def systemctl(*args: str) -> list[str]:
    """G8.5: every systemctl call of the tool, with --no-pager (last, so the command reads as it is typed)."""
    return ["systemctl", *args, "--no-pager"]


def journalctl(*args: str) -> list[str]:
    """G8.5: every journalctl call of the tool, with --no-pager."""
    return ["journalctl", *args, "--no-pager"]


def last_journal_step(host: Host) -> str:
    """The journal's last step, for a stop line when the tool fails or is interrupted (G8.3)."""
    try:
        with open(os.path.join(host.state_dir(), "journal.log"), encoding="utf-8") as f:
            lines = [x.strip(BLANKS) for x in f if x.strip(BLANKS)]
    except OSError:
        return "none written yet"
    if not lines:
        return "none written yet"
    parts = lines[-1].split(" ", 2)
    return " ".join(parts[1:]) if len(parts) > 1 else lines[-1]


def journal(host: Host, step: str, detail: str = "") -> None:
    """INV8, first half: each step is written down BEFORE it runs. Never a secret."""
    ensure_state_dir(host)
    path = os.path.join(host.state_dir(), "journal.log")
    line, changed = plain(_COMMAND.sub(lambda m: m.group(1), f"{step} {detail}"))  # a log line too
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(f"{host.now().strftime('%Y-%m-%dT%H:%M:%SZ')} {line}".rstrip(BLANKS) + (" " + SHOWN_CHANGED if changed
                                                                                   else "") + "\n")
    host.own_step = line.rstrip(BLANKS)  # R233: this process's own last step; the watch's go into the same file
    host.own_steps = [*getattr(host, "own_steps", ()), host.own_step]  # R303: and all of them, in their order


def record_look(host: Host, repo: str, rep: Report, s: dict | None) -> None:
    there, unread = there_or_why(state_path(host), follow=True)
    if there is None:  # row R324: said, never kept silently or not at all
        rep.warn(f"this look is not kept: this tool's record, {state_path(host)}, could not be read ({unread})")
        return
    if (rep.stopped or rep.blocked) and not there:
        return  # R160: a look cut short (a stop, or a step of the person's that nothing may pass) on a computer that
        # never held the record makes none; setup then asks for a look, as it does when none was run
    data = load_state(host)
    keep = {k: v for k, v in (s or {}).items() if k in ("system", "machine", "cores", "mem", "disk", "free",
                                                          "battery", "lid", "os", "sleep_delay", "serves",
                                                          "serves_what")}
    now = host.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    if keep:
        entry = {"time": now, "stopped": rep.stopped, "surveyed": True, "survey": keep, "survey_time": now}
    else:
        # R234 (seen 2026-12-01): a look that stops before its survey records that, and leaves the last survey of this
        # repository's looks as it was, with that survey's own time; it never writes an empty one over it
        prev = (data.get("looks") or {}).get(repo) or {}
        old = prev.get("survey") if isinstance(prev.get("survey"), dict) else {}
        when = prev.get("survey_time") or (prev.get("time") if old and prev.get("surveyed") is not False else "")
        entry = {"time": now, "stopped": rep.stopped, "surveyed": False, "survey": old or {},
                 "survey_time": when if old else ""}
    data.setdefault("looks", {})[repo] = entry
    save_state(host, data)


# ------------------------------------------------------------------------------------------------------- G2 install

SIZE_RULES = (  # (label, at least this many cores, at least this much memory in GB); the first that fits wins
    ("minions-large", 16, 32),
    ("minions-medium", 4, 8),
    ("minions-small", 0, 0),
)
ARCH = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64", "armv7l": "arm"}
CONFIG_SCRIPT = ('read -r T; cd "$1" || exit 9; ACTIONS_RUNNER_INPUT_TOKEN="$T" ./config.sh --unattended '
                 '--url "$2" --name "$3" --labels "$4" --no-default-labels --work _work; rc=$?; unset T; exit $rc')
REMOVE_SCRIPT = 'read -r T; cd "$1" || exit 9; ACTIONS_RUNNER_INPUT_TOKEN="$T" ./config.sh remove; rc=$?; unset T; exit $rc'


def size_label(survey_: dict) -> str:
    """G2.7: the size label from the survey; the thresholds live in SIZE_RULES only."""
    cores = survey_.get("cores") or 0
    mem_gb = (survey_.get("mem") or 0) / 1024 ** 3
    for label, c, m in SIZE_RULES:
        if cores >= c and mem_gb >= m - 0.5:
            return label
    return "minions-small"


# G8.61: GitHub gives a job to any runner that carries every label it asks for, so a Windows computer and a Linux one of the same
# repository never carry the same word: a job says by its label alone which of the two it runs on.
OUR_LABELS = {"Linux": "minions", "Windows": "minions-windows"}


def our_label(system: str | None) -> str:
    return OUR_LABELS.get(system or "", "minions")


def runner_labels(survey_: dict) -> list[str]:
    """G2.7, G2.11: only ours. Never `self-hosted`, an OS or an architecture label."""
    return [our_label(survey_.get("system")), size_label(survey_)]


DEFAULT_MEMORY_PCT = 60  # G4.2: interim fixed defaults until measured values exist (memory high 10 points lower)
MEMORY_FLOOR = 2 * 1024 ** 3  # G4.8: a memory max under this is too little for a job's build, tests and tools
MEMORY_PCT_MOST = 90  # --limits never gives jobs more than this share: something stays the person's


def slice_limits(survey_: dict, chosen: tuple[int, int] | None = None) -> dict:
    """G2.9 / G4.2 / G4.8: what all our runners together may use. Interim fixed defaults (G4.2 is not built): half
    the processors, never less than one (G4.8), and memory max at 60 % with no high mark and no swap for jobs
    (run26: a job held at a high mark with swap to fall into crawls; at the max alone with no swap it fails at once,
    by name). `setup --limits` (G7.8) chooses other shares."""
    total = survey_.get("cores") or 2
    mem = survey_.get("mem") or 4 * 1024 ** 3
    cores, pct = chosen if chosen else (total // 2, DEFAULT_MEMORY_PCT)
    cores = max(1, min(cores, total))
    pct = max(10, min(pct, MEMORY_PCT_MOST))
    return {"CPUQuota": f"{cores * 100}%", "MemoryHigh": "infinity", "MemorySwapMax": "0",
            "MemoryMax": str(int(mem * pct / 100)), "cores": cores, "total_cores": total, "pct": pct, "mem": mem}


def limits_numbers(lim: dict) -> str:
    """G7.8: the limits' real numbers, as every line that names them says them."""
    return (f"jobs here get at most {lim['cores']} of this computer's {plural(lim['total_cores'], 'processor')} and "
            f"{lim['pct']} % of its memory ({gb(int(lim['MemoryMax']))})")


def one_processor_words(lim: dict) -> str:
    # the owner's ruling, 2026-11-23: warned plainly, never refused, never hidden by a rounding
    return ("; this computer has one processor: while a job runs it uses all of it, at low priority, and everything "
            "else here will be slow") if lim["total_cores"] == 1 else ""


def limits_in_words(lim: dict, repo: str | None = None) -> str:
    """G7.8: the limits as the person hears them, with the real numbers and the one way to change them."""
    return (limits_numbers(lim) + f"; the one way to change that is {C0}setup {repo_word(repo)} --limits "
            f"PROCESSORS,PERCENT{C1}, {LIMITS_WORDS}"
            + ("" if repo else f", and your repository's name (owner/name) in place of {PLACEHOLDER}")
            + one_processor_words(lim))


def setup_limits_words(lim: dict, repo: str) -> str:
    """R217 (G8.25, the owner's ruling of 2026-11-27): setup's limits line, its ok line and its copy in the person's
    lines alike, says the real numbers and where the way to change them is shown, and carries no command: in setup's
    output a command for now is only ever the step's. look's own line keeps the command (limits_in_words)."""
    return (limits_numbers(lim) + f"; the way to change that is shown in what look prints for {repo} and in this "
            "tool's README" + one_processor_words(lim))


def plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def memory_floor_line(repo: str, lim: dict) -> str | None:
    """G4.8: None when the memory max reaches the floor; else the stop/warn text with the way out and its cost."""
    if int(lim["MemoryMax"]) >= MEMORY_FLOOR:
        return None
    need = -(-MEMORY_FLOOR * 100 // lim["mem"])  # the smallest whole share that reaches the floor
    head = (f"at most {lim['pct']} % of this computer's memory is {gb(int(lim['MemoryMax']))}, under the "
            f"{gb(MEMORY_FLOOR)} a job needs at the least, so a job would likely be killed by the limit")
    if need > MEMORY_PCT_MOST:
        return head + (f". This computer has {gb(lim['mem'])} in all: too little to give a job "
                       f"{gb(MEMORY_FLOOR)} and keep some for you; it cannot be a minion, and there is no step to take "
                       "on this computer")
    return head + (f". The way out: {C0}setup {repo} --limits {lim['cores']},{need}{C1} gives jobs up to {need} % "
                   f"({gb(lim['mem'] * need / 100)}); while a job runs, that much less memory is left for your own "
                   "work, so the computer may slow down or the system may close other programs")


def parse_limits(raw: str) -> tuple[int, int]:
    """`--limits PROCESSORS,PERCENT`, e.g. `2,70`."""
    m = re.fullmatch(r"\s*(\d+)\s*,\s*(\d+)\s*%?\s*", raw or "")
    if not m or int(m.group(1)) < 1 or not 10 <= int(m.group(2)) <= MEMORY_PCT_MOST:
        raise argparse.ArgumentTypeError(f"write --limits PROCESSORS,PERCENT, e.g. 2,70 (processors at least "
                                         f"1, memory between 10 and {MEMORY_PCT_MOST} %)")
    return int(m.group(1)), int(m.group(2))


def dropin_text(folder: str = "") -> str:
    """G2.9; R88: when the kernel kills a job's process at our memory max, systemd's default (OOMPolicy=stop) stops
    the whole runner service (seen: the runner offline 30 s, the job marked cancelled). The job's process is the one
    that ends; the runner goes on. R89: a stop of the service mid-job skips the job-completed hook, so the stop
    itself ends the idle-sleep hold the job-started hook took (seen: left running, it would hold for 6 hours)."""
    stop_post = ""
    if folder:
        pidf = f"{folder}/_minions/inhibit.pid"
        stop_post = ("ExecStopPost=-/bin/sh -c 'p=\"$(cat " + pidf + " 2>/dev/null)\"; case \"$p\" in \"\"|*[!0-9]*) ;; "
                     "*) kill -TERM -- \"-$p\" 2>/dev/null || kill -TERM \"$p\" 2>/dev/null ;; esac; rm -f " + pidf + "'\n")
    return ("# Windstorm Repo Minions (G2.9): the runner's own unit has Restart=no and does not ask for the network.\n"
            "[Unit]\nWants=network-online.target\n\n"
            f"[Service]\nSlice={SLICE}\nNice=10\nCPUWeight=50\nRestart=on-failure\nRestartSec=30\nOOMPolicy=continue\n"
            + stop_post)


RECORD_NAMES = r"README\.txt|journal\.log|jobs-[A-Za-z0-9_.-]+\.log|kept-env-[A-Za-z0-9_.-]+"  # R209: kept .env files
# R195: the runner archive, by GitHub's own file name for Linux and for a Mac. One pattern: the download takes only
# a name of this form into this tool's folder, and a leave deletes by the same form what a cut download left.
RUNNER_ARCHIVE = (r"actions-runner-(?:(?:linux|osx)-[a-z0-9]+-[0-9]+\.[0-9]+\.[0-9]+\.tar\.gz|"
                  r"win-[a-z0-9]+-[0-9]+\.[0-9]+\.[0-9]+\.zip)")  # G8.50: and Windows'
STATE_NAMES = (r"minions(\.copy)?\.json(\.tmp(-\d+-[0-9a-f]{8})?)?|minions\.(lock|turn|lend)|journal\.log|"  # R205, R208, R297
               r"claude-settings-\d{8}T\d{6}Z\.json|"  # R368
               + RUNNER_ARCHIVE)


def delete_ours(folder: str, names: str) -> list[str]:
    """R129 (family rule 23): in a folder of our own name, only what this tool wrote, file by file by its exact name
    format; the folder itself only when then empty. A thing there that is not ours is left, and named back."""
    try:
        entries = os.listdir(folder)
    except FileNotFoundError:
        return []
    except OSError:
        return [folder]
    left = []
    # R205: the tool's second copy goes first and the lock files last, so a cut between two removals never leaves the copy
    # there with the record gone (that home is never read as fresh); by this order, not by how the names sort.
    for n in sorted(entries, key=lambda n: (n != RECORD_COPY, n in (LOCK_NAME, TURN_NAME), n)):
        p = os.path.join(folder, n)
        if re.fullmatch(names, n) and os.path.isfile(p) and not os.path.islink(p):
            try:
                os.remove(p)
            except OSError:
                left.append(n)
        else:
            left.append(n)
    if not left:
        try:
            os.rmdir(folder)
        except OSError:
            return [folder]
    return left


UNIT_RE = r"actions\.runner\.[A-Za-z0-9_.@-]+\.service"


def unit_name(folder: str, runner_name: str) -> str:
    """Rule 28 (R127): the tool names and writes the runner's unit itself, by the runner's own convention, from parts
    it chose (the folder's name and the runner's name); root never runs the runner's svc.sh."""
    base = os.path.basename(folder.rstrip("/"))
    return re.sub(r"[^A-Za-z0-9_.@-]", "-", f"actions.runner.{base}.{runner_name}.service")


def unit_named_by_runner(host: Host, folder: str, runner_name: str | None) -> str:
    """R96: a setup cut before it recorded the unit; the runner's own .service file names it, read as the runner user.
    R167 (FAULT 2): with that user gone nothing is tried as it; the name this tool gives the unit (unit_name, from the
    folder and the runner's name in the record) is used when root's own unit file of that name is there."""
    if runner_gone(host):
        named = unit_name(folder, runner_name) if runner_name else ""
        return named if named and root_test(host, unit_path(named)) is not False else ""
    rc, named = as_runner(host, ["cat", f"{folder}/.service"])  # R128: as the runner user
    return named.strip(BLANKS) if rc == 0 and re.fullmatch(UNIT_RE, named.strip(BLANKS)) else ""


def unit_text(folder: str, unit: str) -> str:
    """GitHub's own unit template (actions.runner.service.template), filled in here: the runner runs as the runner
    user from its own folder; root owns this file and no job can change it. One change from GitHub's template
    (R131): KillMode=mixed, not process: at a stop the runner alone gets SIGTERM, and whatever a job left running in
    the service (nohup, setsid, a double fork) is ended once the runner has gone, never left behind."""
    what = unit[len("actions.runner."):-len(".service")]
    return ("# Windstorm Repo Minions (R127): GitHub's runner unit, written by this tool, owned by root.\n"
            f"[Unit]\nDescription=GitHub Actions Runner ({what})\nAfter=network-online.target\n\n"
            f"[Service]\nExecStart={folder}/runsvc.sh\nUser={RUNNER_USER}\nWorkingDirectory={folder}\n"
            "KillMode=mixed\nKillSignal=SIGTERM\nTimeoutStopSec=5min\n\n[Install]\nWantedBy=multi-user.target\n")


def slice_text(limits: dict) -> str:
    return ("# Windstorm Repo Minions: every runner of ours on this computer, together (G2.9, G4.2, G12.1).\n"
            "[Unit]\nDescription=Windstorm Repo Minions runners\nBefore=slices.target\n\n"
            f"[Slice]\nCPUQuota={limits['CPUQuota']}\nMemoryHigh={limits['MemoryHigh']}\nMemoryMax={limits['MemoryMax']}\n"
            f"MemorySwapMax={limits.get('MemorySwapMax', 'infinity')}\n")


def root_file(host: Host, path: str, text: str, mode: str = "0644") -> tuple[int, str]:
    """R134: a file root writes for this tool, then given its owner and mode by name (root:root, 0644 unless said),
    never left to whatever umask the write ran under. The first answer that is not 0 is returned."""
    for argv, inp in ((["tee", path], text), (["chown", "root:root", path], None), (["chmod", mode, path], None)):
        rc, out = sudo(host, argv, input=inp)
        if rc != 0:
            return rc, out
    return 0, ""


# R262 (G2.31): sudo's refusal of `sudo -n` with no admin ticket, in each wording seen: the classic sudo's, and
# sudo-rs's (Ubuntu 26.04's default sudo, seen 2026-12-08 on a stock Ubuntu 26.04.1 virtual machine)
def sudo_answer(rc: int, out: str) -> str:
    """R262 (G2.31): what a `sudo -n` step's exit and words say, in three answers. "refused": sudo refused for want of
    the password, in a wording known here. "unknown": it did not run the step and said why in words not known here
    (it wrote at least one line, and every line it wrote is sudo's own). "": it ran, or the step's own program
    answered (a silent exit is the step's own: sudo refuses in words), so the answer is that program's to read. An
    "unknown" is said as could not be read, never as a promise not kept. Both refusal wordings are on
    docs/phrases.md: sudo 1.9's and sudo-rs's (Ubuntu 26.04's default sudo)."""
    if rc == 0:
        return ""
    if "a password is required" in said(out) or "interactive authentication is required" in said(out):
        return "refused"
    lines = [x.strip(BLANKS) for x in lines_of(said(out)) if x.strip(BLANKS)]
    return "unknown" if lines and all(x.startswith(("sudo:", "sudo-rs:")) for x in lines) else ""


def refused_next(host: Host) -> str:
    """R265: the next step after a refused `sudo -n` names only what this command met. Where it opened admin rights
    (the password asked once, or found open), G2.12's words: the permission ran out or belongs to another terminal.
    Where it asked for none, never a password the person did not type: with no terminal, the person's own terminal;
    with one, sudo -v there, the person's own step."""
    again = "(what was done is read back, never done twice)"
    if _ASKED.get("admin") == "open":
        return ("sudo's permission ran out or belongs to another terminal: run the same command again from the terminal "
                f"where you typed the password {again}")
    if _ASKED.get("admin") == "no terminal" or not host.isatty():
        return ("sudo needs the admin password for this step, and no terminal here can ask for it: run the same command "
                f"again in your own terminal, where sudo can ask for it {again}")
    return ("sudo needs the admin password for this step, and this command asked for none: type sudo -v in this "
            f"terminal (sudo asks for the password; that step is yours), then run the same command again {again}")


def sudo(host: Host, argv: list[str], input: str | None = None, timeout: int = 600) -> tuple[int, str]:
    """An admin step: always `sudo -n` (the password was asked once, before the first step). The answer carries
    `sudo_said`, sudo_answer's word for it (R262), read where a refusal must not read as a verdict."""
    full = ["sudo", "-n"] + argv
    if _STEP["late"]:  # R300: an earlier step of this run may still be at work
        raise StillAtWork()
    if _STEP["earlier"]:
        out = Out("", f"not started: an earlier run's admin step, {_STEP['earlier'].get('what')}, may still be at work")
        out.sudo_said = "held"
        return 127, out
    rc, out = host.run_in(full, input, timeout) if input is not None else host.run(full, timeout)
    kind = sudo_answer(rc, out)
    if kind == "refused":  # G2.12: sudo's refusal, on its standard error (R168), in either wording (R262)
        out = Out(str(out), getattr(out, "err", "").rstrip("\n") + "\n" + refused_next(host))
    elif kind == "unknown":  # R262: words of sudo's not known here: they stand as sudo gave them, and no cause is said
        out = Out(str(out), getattr(out, "err", "").rstrip("\n") + (
            "\nsudo answered in words this tool does not know (above): whether it ran this step, and what the step "
            "would have read or done, is not known"))
    else:  # both streams kept, whatever kind of answer the host gave
        out = out if isinstance(out, Out) else Out(str(out), getattr(out, "err", ""))
    out.sudo_said = kind
    if late(out) and _GUARD["depth"]:
        pid = (_STEP["now"] or {}).get("pid")
        _STEP["late"] = {"what": step_words(full), "pid": pid, "limit": late(out),
                          "call": RAN_OUT[-1] if RAN_OUT else None}
    return rc, out


def as_runner(host: Host, argv: list[str], input: str | None = None, timeout: int = 600) -> tuple[int, str]:
    return sudo(host, ["-u", RUNNER_USER, "--"] + argv, input, timeout)


def mask(text: str, secret: str | None) -> str:
    if not secret:
        return text
    if isinstance(text, Out):  # R168: both streams masked, each kept on its own
        return Out(str(text).replace(secret, "***"), text.err.replace(secret, "***"))
    return text.replace(secret, "***")


def tail(text: str, n: int = 3) -> str:
    """The last lines a run wrote, for words shown to the person: both streams (R168, said)."""
    got = [x.strip(BLANKS) for x in lines_of(said(text)) if x.strip(BLANKS)]
    return " / ".join(got[-n:])


def check_fresh_look(host: Host, repo: str, rep: Report) -> dict | None:
    """G2.1: a `look` of the same repository on this computer, under an hour old, with no `stop` line."""
    entry = (load_state(host).get("looks") or {}).get(repo)
    if not entry:
        rep.stop(f"no look of {repo} on this computer yet: run {C0}look {repo}{C1} first")
        return None
    try:
        when = dt.datetime.strptime(entry["time"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except (KeyError, ValueError):
        rep.stop(f"the last look of {repo} cannot be read: run {C0}look {repo}{C1} first; then setup again")
        return None
    now = host.now()
    age = (now - when).total_seconds()
    if age < 0:  # R213: stamped later than this clock (a clock moved back after it): never a negative age, never fresh
        rep.stop(f"the last look of {repo} is stamped {entry['time']}, later than this computer's clock ({stamp(now)}), "
                 f"so it is not taken for a fresh look: run {C0}look {repo}{C1} again; then setup again")
        return None
    if age > LOOK_MAX_AGE_S:
        rep.stop(f"the last look of {repo} is {int(age // 60)} minutes old: run {C0}look {repo}{C1} first; then setup again (setup needs one "
                 "under an hour old)")
        return None
    if entry.get("stopped"):
        rep.stop(f"the last look of {repo} ended with a stop line: settle that first, then look again")
        return None
    if not entry.get("survey") or entry.get("surveyed") is False:  # R234: a survey kept from an earlier look is not this one's
        rep.stop(f"the last look of {repo} did not reach its end: settle what it asked, then look again")
        return None
    rep.ok(f"a look of {repo} {int(age // 60)} minute(s) ago, with no stop")
    return entry


def check_beside_live(survey_: dict, repo: str, yes: bool, rep: Report) -> bool:
    """G1.7, R72: a computer that serves something live is named at setup too, and setup goes on only on the person's
    yes in words; otherwise nothing is touched."""
    if "serves" not in survey_:
        rep.stop(f"the last look of {repo} did not say whether this computer serves something live (an older version "
                 f"of this tool made it): run {C0}look {repo}{C1} first; then setup again")
        return False
    if not survey_["serves"]:
        return True
    what = survey_.get("serves_what") or "something live"
    lead = ("whether this computer serves something live could not be read whole" if what.startswith(LIVE_UNREAD)
            else "this computer serves something live")  # R266
    if yes:
        rep.ok(f"{lead} ({what}); you said yes to jobs beside it, and "
               + ("this version sets no limit for them" if survey_.get("system") == "Windows" else "they get only the limits below"))
        return True
    rep.need(f"{lead} ({what}), and a job here would share its processors, memory and "
             f"disk. {nothing_changed()}. Choose another computer, or, if you want jobs here anyway, say yes in words: "
             f"{C0}setup {repo} --beside-live-too{C1}")
    return False


def ask_admin_once(host: Host, rep: Report, interactive: bool, cmd: str = "setup") -> bool:
    """G2.2: the admin password is the person's step, asked once (sudo -v); every later step is `sudo -n`."""
    asked = ("sudo", cmd) in _ASKED["answers"]  # R208 (k): typed in an earlier round of this same command
    first = (1, "") if asked else host.run(["sudo", "-n", "true"])
    if first[0] == 0:
        rep.ok("admin rights ready (sudo did not need to ask now)")
        _ASKED["admin"] = "open"  # R265
        return True
    if late(first[1]):  # R266: a sudo that gave no answer is not one that needs the password
        rep.stop(late_words("sudo, asked whether admin rights are open (sudo -n true),", first[1],
                            "so whether they are was not read: nothing was touched" + record_only()) + ". "
                 + settle_first(f"run {cmd} again"))
        return False
    if interactive:
        rep.need("type this computer's admin password once, where sudo asks for it below (this step is yours)",
                 blocks=False, answered_here=True)
        took = outside_hold(("sudo", cmd), host.sudo_validate) == 0
        again = host.run(["sudo", "-n", "true"]) if took else (1, "")
        if took and again[0] == 0:
            rep.ok("admin rights ready (asked once)")
            _ASKED["admin"] = "open"  # R265
            return True
        if took and late(again[1]):  # R266: never "does not keep admin rights open" from a sudo that gave no answer
            rep.stop(late_words("sudo took the password; asked then whether admin rights are open (sudo -n true), it",
                                again[1], "so whether they are was not read: nothing was touched" + record_only()) + ". "
                     + settle_first(f"run {cmd} again"))
            return False
        if took:  # R155: the password was right; this computer keeps no admin ticket between steps (timestamp_timeout=0)
            rep.stop("sudo took the password, but this computer does not keep admin rights open between one step and "
                     "the next (sudo's timestamp_timeout is 0 here, or its ticket is not kept for this terminal), and "
                     f"this tool's admin steps each need them: nothing was touched{record_only()}. Your next step: an "
                     "admin of this "
                     "computer lets sudo keep them a few minutes (timestamp_timeout above 0, with visudo), then "
                     "run the same command again")
            return False
        rep.stop(f"sudo did not take the password (or it was not typed): nothing was touched{record_only()}. Run the "
                 "same command "
                 "again and type the password where sudo asks")
        return False
    rep.need(f"this needs this computer's admin password once: run {C0}sudo -v{C1} in your terminal, then run {cmd} again "
             "from that same terminal")
    return False


def runner_user_state(host: Host) -> tuple[str, str]:
    """R129 (rule 28, three answers): ("absent", ""), ("there", uid) or ("unread", what was said).
    R172 (rule 30, A PROGRAM IS ASKED IN ONE LANGUAGE): on Linux the answer is getent's exit code and its passwd
    line's third field, made for programs: 0 with the line is there, 2 is not there (getent's own code for a key it
    did not find), anything else could not be read. No word of any language is matched. macOS has no getent: there
    `id -u` is read in the account's own language, since on a Mac the environment is passed on unchanged; its words
    "no such user" are on the list of phrases, not seen on a Mac yet."""
    if host.system() == "Darwin":
        rc, out = host.run(["id", "-u", RUNNER_USER])
        if rc == 0 and out.strip(BLANKS).isdigit():
            return "there", out.strip(BLANKS)
        if rc == 1 and "no such user" in said(out).lower():  # R168: id says so on its standard error
            return "absent", ""
        return "unread", tail(out) or f"exit {rc}"
    rc, out = host.run(["getent", "passwd", RUNNER_USER])
    fields = out.strip(BLANKS).split(":") if rc == 0 else []
    if rc == 0 and len(fields) >= 7 and fields[0] == RUNNER_USER and fields[2].isdigit():
        return "there", fields[2]
    if rc == 2 and not out.strip(BLANKS):
        return "absent", ""
    return "unread", tail(out) or f"getent answered code {rc}"


USER_MARK = "Windstorm Repo Minions"  # R301: how the mark begins that setup gives the runner user (its comment field)


def begun_user(host: Host, data: dict) -> str:
    """R301, three answers for a runner user that a setup began to make and did not write down as made: "made" (it is
    there and carries the very mark the record holds, so that setup's useradd made it), "not known" (it is there with
    no such mark, or could not be read), "not made" (read absent). "" where the record says no such beginning."""
    mark = ((data.get("begun") or {}).get("user") or {}).get("mark")
    if not mark:
        return ""
    kind, _ = runner_user_state(host)
    if kind == "absent":
        return "not made"
    rc, out = host.run(["getent", "passwd", RUNNER_USER]) if kind == "there" else (1, "")
    fields = out.strip(BLANKS).split(":") if rc == 0 else []
    return "made" if len(fields) >= 7 and fields[4] == mark else "not known"


def user_made(host: Host, data: dict) -> bool:
    """R129, R301: whether this tool made the runner user: its record says so, or the user carries the mark that the
    record says a setup began to make it with."""
    return bool(data.get("runner_user_made")) or begun_user(host, data) == "made"


def begun_away(data: dict, what: str) -> None:
    """R301: one beginning is over, and its entry goes; the caller saves."""
    begun = data.get("begun") or {}
    begun.pop(what, None)
    if not begun:
        data.pop("begun", None)


def settle_begun_user(host: Host, rep: Report) -> None:
    """R301: a setup cut while it made the runner user left only the beginning in the record. Where the user is there
    with that setup's own mark, the record says now that this tool made it. Anything else is left as it reads."""
    known = load_state(host)
    if begun_user(host, known) != "made":
        return
    at = known["begun"]["user"].get("at")
    known["runner_user_made"] = True
    begun_away(known, "user")
    save_state(host, known)
    rep.ok(f"the user {RUNNER_USER} is this tool's own: a setup began to make it at {at} and ended before it wrote that "
           "down; the user carries that setup's mark, so the record says it now")


def begun_user_words(host: Host) -> str:
    """R301: for a runner user the record does not say this tool made: what the record does say of it."""
    known = load_state(host)
    if begun_user(host, known) != "not known":
        return ""
    return (f" This tool's record says that a setup began to make a user of that name at {known['begun']['user'].get('at')} "
            "and ended before it read it as made. The user here does not carry the mark that setup gives, so whether "
            "this tool made it is not known.")


def begun_packages(data: dict) -> str:
    """R301: when a setup began the runner's dependency script and did not read what it added; "" where none did."""
    return ((data.get("begun") or {}).get("packages") or {}).get("at") or ""


APT_LOG = "/var/log/apt/history.log"


def packages_log(host: Host) -> str:
    """R301: where this system's own list of what was installed, and when, can be read."""
    return f"; {APT_LOG} lists what was installed here, and when" if host.there(APT_LOG) else ""


def runner_gone(host: Host) -> bool:
    """R167 (FAULT 2, rule 7 AND FOR A TOOL THAT ACTS AS ANOTHER ACCOUNT): the runner user read absent, from its own
    state, never from trying an act as it. Where it is gone nothing is tried as it, and nothing inside its home is
    deleted: what could only be removed as that user stays and is named (rule 28)."""
    return runner_user_state(host)[0] == "absent"


def kept_home_command() -> str:
    """R167 (2026-11-24): the one whole command for a home whose user is gone, as printed. Its
    sighting in PRINTED_COMMANDS is the rehearsal on a stock machine, typed by hand (G8.16)."""
    return f"{C0}sudo rm -rf --one-file-system /home/{RUNNER_USER}{C1}"  # the name has no character a shell reads


MOUNTS = "/proc/self/mountinfo"  # the mount table as you see it: field 5 is the mount point, made for programs


def mounts_inside(host: Host, folder: str, itself: bool = False) -> tuple[list[str], str]:
    """R167, R309 (seen 2026-12-13, a stock Ubuntu 24.04.5): what is mounted inside the folder, another disk or a folder
    of the same one, in the table's order, and "" or why the table could not be read: never "nothing is mounted" from a
    read that gave no table. Neither `find -xdev` nor `rm --one-file-system` stops at a mounted folder of the same disk.
    `itself`: the folder's own place counts too. The kernel writes a blank, a tab, a line feed and a backslash in a name
    as a backslash and three octal digits."""
    text, why = host.read_checked(MOUNTS)
    rows = [words_of(line) for line in lines_of(text or "")]
    if why or not rows or any(len(f) < 5 for f in rows):
        return [], why or f"{MOUNTS} is not there, or is no list of mounts"
    top = folder.rstrip("/")
    at = [re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), f[4]) for f in rows]
    return [x for x in at if x.startswith(top + "/") or (itself and x == top)], ""


def umount_step(mounts: list[str]) -> str:
    """R309: the step that takes each mount away, the last made first; it deletes nothing in it."""
    say = []
    for m in reversed(mounts):
        if m.isprintable() and "\ufffd" not in m:
            say.append(f"{C0}sudo umount {shlex.quote(m)}{C1}")
        else:  # a command with such a name is not one a person can copy
            say.append(f"take away the mount at {plain(m)[0]} (its name holds a character that does not print)")
    return "; then ".join(say)


def mounted_names(mounts: list[str]) -> str:
    return ", ".join(plain(m)[0] for m in mounts)


def kept_home_step(host: Host) -> str:
    """The step for a kept home: the one whole command, and before it whatever is mounted inside: a folder of the same
    disk would be emptied by it, another disk is skipped and the home stays (R309)."""
    m, why = mounts_inside(host, f"/home/{RUNNER_USER}")
    if why:
        return (f"first see that no disk and no folder is mounted inside it, since deleting this home can delete what is in one "
                f"(this tool could not read whether one is: {why}); then {kept_home_command()}")
    if m:
        return (f"first take away what is mounted inside it ({mounted_names(m)}), since deleting this home also deletes what is in a "
                f"mounted folder of the same disk, and stops at another disk: {umount_step(m)}; then {kept_home_command()}")
    return kept_home_command()


def kept_home_made(host: Host) -> bool:
    """Change 2 (2026-11-24): whether this tool's record says it made the user whose home is kept:
    runner_user_made, or runner_home_left (this tool's own userdel left that home, and its record says so)."""
    known = load_state(host)
    return bool(known.get("runner_user_made") or known.get("runner_home_left"))


def kept_home_said_made(host: Host) -> bool:
    """R222: for the words only (the why and its step, which never disagree), whether this tool's record says it made
    the user whose home is kept: the state (kept_home_made), or the latest section of the person's list (the home's
    entry, or the mark a leave wrote while the state still said so: uninstall --all deletes the state). Never a
    reason to delete anything: the rmdir of an empty home reads kept_home_made alone, as before."""
    return kept_home_made(host) or home_on_record(host) or home_made_on_record(host)


def kept_home_why(host: Host) -> str:
    """Change 2: what was read, then how it came about, said only from this tool's record (rule 9)."""
    read = (f"the user {RUNNER_USER} is not on this computer, the folder is, and this tool deletes in a runner's home "
            "only as that user")
    known = load_state(host)
    if known.get("runner_home_left") or home_on_record(host):  # R136: named in the person's record, never deleted
        how = ("this tool made that user and removed it; the folder holds what the runner user did not make (the whole "
               f"list is in {os.path.join(host.record_dir(), 'left-behind.txt')}), so it stays")
    elif known.get("runner_user_made") or home_made_on_record(host):  # R222: or the mark, as the state said it then
        how = "this tool made that user and it is no longer here"
    else:
        how = "this tool's record does not say it made a user of that name"
    return f"{read}; {how}"


# R309 (seen 2026-12-13, a stock Ubuntu 24.04.5): the line typed as printed deleted a person's own files in that home,
# and nothing beside it said so.
KEEP_FIRST = "move out of that folder whatever you want to keep; then delete it, with everything still in it: "


def keep_first(host: Host) -> str:
    """R309: the same, and the list to read first where an uninstall wrote one that names this home."""
    return (f"read the list {left_behind_path(host)} first; " if home_on_record(host) else "") + KEEP_FIRST


def kept_home_next(host: Host, then: str = "", made: bool | None = None) -> str:
    """Change 2: the rm line is THE step only where the record says this tool made the user; with no record it is
    said by what was read of it: if it is left from this tool's runner, that line; if it is something else of
    yours, move it away. `then` is what follows each (setup's "then run the same command again")."""
    after = f"; then {then}" if then else ""
    # R222: the step is the form that belongs to the why printed beside it (kept_home_why): where the person's record
    # says this tool made that user and removed it, the step is the made form too (uninstall --all deletes the state)
    if kept_home_said_made(host) if made is None else made:
        return f"Your next step: {keep_first(host)}{kept_home_step(host)}{after}"
    return (f"If you know it is left from this tool's runner, your next step: {keep_first(host)}"
            f"{kept_home_step(host)}{after}. If it is something else of yours, move it away" + (f" first{after}" if then else ""))


# Change 4 (2026-11-24; seen on a stock Ubuntu 24.04.5, vm/run61): userdel, with or without
# -r, leaves the user's crontab and at jobs. cron runs a crontab by the user's NAME and at runs a job as the NUMBER that
# owns its file, and useradd gives the same number again, so a new user of that name runs both.
# Where each kind of system keeps them (as its packages ship them): only Debian's, on Ubuntu 24.04.5, has been seen.
SPOOLS = {"debian": ("/var/spool/cron/crontabs", "/var/spool/cron/atjobs"),
          "fedora": ("/var/spool/cron", "/var/spool/at"),
          "arch": ("/var/spool/cron", "/var/spool/atd")}
AT_FILE = re.compile(r"^[a-z=]([0-9a-f]{5})[0-9a-f]{8}$")  # at's own file name: queue, job number, minute (hex)


def left_schedules(host: Host) -> tuple[list[tuple[str, str]], list[str]]:
    """Change 4: with the runner user read absent, what it scheduled that a new user of its name would run, read as
    root by name and by number, no words: (what, the step that removes it) for each, and what could not be read.
    Each of the two has three answers (2026-11-24). "No cron" and "no at" are read only
    from that spool folder's own absence; a system whose layout this tool does not know is "could not be read". The
    crontab is read by its file (crontab -l -u answers "user unknown" for a gone user, exit 1, so it cannot be
    asked); at's jobs are the files whose owner number has no user (find -nouser), each job's number from the file's
    name, a value this tool did not write: a name that is not at's own form is "could not be read"."""
    found, unread = [], []
    kind = os_release_id(host)
    if kind not in SPOOLS:
        return [], [f"where cron and at keep their jobs on this kind of system (this tool knows Debian's, Ubuntu's, "
                    "Fedora's and Arch's layouts only)"]
    cron, at = SPOOLS[kind]
    t = root_test(host, cron)
    if t is None:
        unread.append(f"whether cron's folder {cron} is there" + in_words(test_why(cron)))
    elif t:
        f = f"{cron}/{RUNNER_USER}"
        t = root_test(host, f)
        if t is None:
            unread.append(f"whether {f} is there" + in_words(test_why(f)))
        elif t:
            found.append((f"the crontab {f}", f"sudo rm {f}"))
    t = root_test(host, at)
    if t is None:
        unread.append(f"whether at's folder {at} is there" + in_words(test_why(at)))
    elif t:
        rc, out = sudo(host, ["find", at, "-maxdepth", "1", "-type", "f", "-nouser", "-printf", "%f %U\\n"])
        if rc != 0:
            unread.append(f"the at jobs in {at} ({code_words('find', rc, out)})")
        else:
            jobs, odd = {}, 0
            for line in lines_of(out):
                f = words_of(line)
                m = AT_FILE.match(f[0]) if len(f) == 2 and f[1].isdigit() else None
                if m:
                    jobs.setdefault(int(m.group(1), 16), f[1])
                elif line.strip(BLANKS):
                    odd += 1
            if odd:
                unread.append(f"{odd} file(s) in {at} whose owner has no user and whose name is not at's own form")
            for job, uid in sorted(jobs.items()):
                found.append((f"at job {job} (its file's owner is number {uid}, which no user on this computer has)",
                              f"sudo atrm {job}"))
    return found, unread


def schedules_words(found: list[tuple[str, str]]) -> str:
    return (f"{'; '.join(w for w, _ in found)}. A new user of that name would run them: cron runs a crontab by the "
            "user's name, and at runs a job as the number that owns it, which a new user can be given again")


def schedules_steps(found: list[tuple[str, str]]) -> str:
    return "; ".join(f"{C0}{s}{C1}" for _, s in found)


def schedules_stayed(found: list[tuple[str, str]], unread: list[str]) -> str:
    """Change 4: what uninstall leaves of a gone user's schedules, with why, as warned and in the census."""
    parts = []
    if found:
        parts.append(f"left by a user named {RUNNER_USER} that is not on this computer: {schedules_words(found)}. This "
                     "tool runs nothing as a user that is gone and does not delete them. They are yours: to remove "
                     f"them, {schedules_steps(found)}")
    if unread:
        parts.append(f"what a user named {RUNNER_USER} left scheduled: not read ({'; '.join(unread)})")
    return "; ".join(parts)


# R210: a runner service of this tool's own naming form: unit_name's, with setup's runner name (minions-HOST)
OWN_UNIT = r"actions\.runner\.[A-Za-z0-9_.@-]+-[A-Za-z0-9_.@-]+\.minions-[A-Za-z0-9-]+\.service"
# R210: a part of this tool's naming form in its two folders: a repository's owner-name (hook_dir, records_dir_of)
OWN_PART = r"[A-Za-z0-9-]+-[A-Za-z0-9._-]+"


def own_form_parts(path: str, what: list[str]) -> list[str]:
    """R210: of what a folder of this tool's holds (each "NAME (kind)"), the parts of this tool's own naming form."""
    if path not in (HOOKS_ROOT, RECORDS_ROOT):
        return []
    return [w for w in what if " (a folder" in w and re.fullmatch(OWN_PART, w.split(" (")[0])]  # a repository's is a folder


def held_words(rep: "Report", paths: list[str], who: str) -> str:
    """R210: what a folder that stays holds, said from what was read: where a part of this tool's naming form is there,
    "this tool's record here does not name" (never "did not make")."""
    foreign = rep.stayed.get("foreign") or {}
    parts = [str(x) for p_ in paths if p_ in foreign for x in foreign[p_][1]]
    if any("did not answer in time" in x for x in parts):  # R267: a read with no answer says nothing of who made it
        return "could not be read to be this tool's"
    own = any(own_form_parts(p_, foreign[p_][1]) for p_ in paths if p_ in foreign)
    return "this tool's record here does not name" if own else who


def unit_now(host: Host, unit: str) -> tuple[str, str, bool]:
    """R210, read as the person, three answers each: whether the unit runs now (is-active), and whether it starts at a
    restart (is-enabled: enabled starts it at boot; disabled, masked and enabled-runtime, which does not outlast a
    restart, do not; any other answer is not read). The third value: it can still run (runs now, starts at a
    restart, or either could not be read)."""
    rc, out = host.run(systemctl("is-active", unit))
    w = (words_of(out) or [""])[0]
    run_k = "yes" if w in RUNNING_STATES else "no" if w in ("inactive", "failed") else "unread"
    run = {"yes": "it runs now", "no": "it does not run now"}.get(
        run_k, f"whether it runs now could not be read ({first_words(rc, out)})")
    rc, out = host.run(systemctl("is-enabled", unit))
    w = (words_of(out) or [""])[0]
    if w == "enabled":
        boot_k, boot = "yes", "it starts again when this computer restarts, as systemd reads it enabled"
    elif w in ("disabled", "masked", "masked-runtime"):
        boot_k, boot = "no", f"it does not start when this computer restarts, as systemd reads it {w}"
    elif w == "enabled-runtime":
        boot_k, boot = "no", ("systemd reads it enabled-runtime: enabled until this computer restarts, and not after "
                              "it")
    else:
        boot_k, boot = "unread", f"whether it starts when this computer restarts could not be read ({first_words(rc, out)})"
    return run, boot, run_k != "no" or boot_k != "no"


def own_unit_files(host: Host) -> tuple[list[str] | None, str]:
    """R210: the unit files of this tool's naming forms on this computer, read from systemd's list of unit FILES: a
    unit that is disabled and does not run is often not loaded, so not in list-units (seen on systemd 255). Read with
    systemd's own legend, whose last line counts what it listed ("N unit files listed.", on standard output): that
    line is the answer, at exit 0 and at exit 1 alike (seen on systemd 249, 255 and 259: exit 1 for none, exit 0 for
    some; exit 0 with none listed is read as none too). Three answers: the names; none (0 listed); None with why, at
    any other exit or with no such line (a warning on standard error is never read as the answer)."""
    rc, out = host.run(systemctl("list-unit-files", "actions.runner.*", "minions*"))
    rows = [x for x in lines_of(out) if x.strip(BLANKS)]
    m = re.fullmatch(r"(\d+) unit files? listed\.", rows[-1].strip(BLANKS)) if rows else None
    if rc in (0, 1) and m:
        names = sorted({words_of(x)[0] for x in rows[:-1] if not x.startswith("UNIT FILE")})
        if len(names) <= int(m.group(1)):
            return names, ""
    return None, first_words(rc, out)


def unit_repo_words(unit: str) -> str:
    """R210: the repository a runner service's name carries, as its name carries it (owner and name, joined by a dash
    as setup joins them, so it is not split back)."""
    m = re.fullmatch(r"actions\.runner\.(.+)\.minions-[A-Za-z0-9-]+\.service", unit)
    return m.group(1) if m else unit


def lost_setup(host: Host, data: dict) -> dict | None:
    """R210: what carries this tool's own names on this computer that its record here does not name: the runner user
    (setup's one name for it) when the record does not say this tool made it, and runner services of this tool's naming
    form that no entry of the record names, read from systemd's loaded units and from its unit files; with what else
    of its names is here (the slice and the watch, the runner user's home, its two folders). Read as the person, no
    admin rights, three answers: a read with no answer is kept in "unread" and said, never taken for none. None only
    when every read answered and nothing unnamed is here, or on a computer where setup never runs (not Linux, or
    systemd read not running it). "live": something of it can still run (a service that runs now, starts at a
    restart, or either was not read; a process of the runner user that runs or was not read; a read not answered)."""
    if host.system() != "Linux" or systemd_runs_here(host) is False:
        return None
    named = set()
    for part in ("runners", "setting_up"):
        for m in (data.get(part) or {}).values():
            if isinstance(m, dict) and m.get("unit"):
                named.add(m["unit"])
    found = {"user": False, "units": [], "more": [], "unread": [], "pids": None, "live": False}
    kind, said_ = runner_user_state(host)
    if kind == "there" and not user_made(host, data):  # R301: or by the mark of a setup that was cut
        found["user"] = True
    elif kind == "unread":
        found["unread"].append(f"whether the user {RUNNER_USER} is here ({said_})")
    rc, out = host.run(systemctl("list-units", "--all", "--plain", "--no-legend", "actions.runner.*", "minions*"))
    units = {words_of(x)[0] for x in lines_of(out) if x.strip(BLANKS) and not x.startswith("0 ")} if rc == 0 else set()
    if rc != 0:
        found["unread"].append(f"systemd's units ({first_words(rc, out)})")
    files, why = own_unit_files(host)
    if files is None:
        found["unread"].append(f"systemd's unit files ({why})")
    units |= set(files or [])
    for u in sorted(units):
        if re.fullmatch(OWN_UNIT, u) and u not in named:
            found["units"].append((u, *unit_now(host, u)))
    if not (found["user"] or found["units"] or found["unread"]):
        return None
    found["more"] = [f"the unit {u}" for u in (SLICE, f"{WATCH_UNIT}.timer", f"{WATCH_UNIT}.service") if u in units]
    for path in (f"/home/{RUNNER_USER}", HOOKS_ROOT, RECORDS_ROOT):
        t = host.there(path)
        if t:
            found["more"].append(f"the folder {path}")
        elif t is None:
            found["unread"].append(f"whether the folder {path} is here")
    if found["user"]:
        try:
            found["pids"] = runner_pgrep(host)
        except PidsUnread as e:
            found["pids"] = str(e)
    found["live"] = (any(live for _, _, _, live in found["units"]) or bool(found["unread"])
                     or (found["user"] and found["pids"] != []))
    return found


def lost_words(host: Host, found: dict) -> str:
    """R210: said from what was read, never from a record that does not name a thing: what carries this tool's own
    names here and its record does not name; what else of its names is here; that this version has no road to take it
    on again or off; a step that deletes the runner user only when none of its processes runs (read first) and no
    runner service of this tool's form is here; GitHub's place for a repository's runners."""
    path = state_path(host)
    things = ([f"the user {RUNNER_USER}"] if found["user"] else []) + [
        f"the runner service {u} ({run}; {boot})" for u, run, boot, _ in found["units"]]
    if not things:  # every read that answered found nothing unnamed; what was not read is said, never taken for none
        return (f"could not read whether this computer holds what carries this tool's own names that this tool's record "
                f"here, {path}, does not name. Not read: {'; '.join(found['unread'])}. So nothing is said to be "
                f"here or not, this command changed nothing here{record_only()} and asked GitHub nothing. "
                + settle_first())
    there, unread = there_or_why(path)  # row R324: never "not there" for what was not read
    rec = (f"this tool's record here, {path}, could not be read ({unread})" if there is None else
           f"this tool's record here, {path}, is not there" if not there else
           f"this tool's record here, {path}, does not name {'it' if len(things) == 1 else 'them'}")
    words = (f"this computer holds what carries this tool's own names, and {rec}: {'; '.join(things)}"
             + (f". Also of this tool's names here: {', '.join(found['more'])}" if found["more"] else "")
             + (f". Not read: {'; '.join(found['unread'])}" if found["unread"] else "")
             + ". It may be left by an earlier setup of this tool whose record was lost, or be someone else's of the "
             "same names: this version has no road of its own to take it on again or to take it off, and it never takes "
             f"over, or removes, what its record does not show it made, so this command changed nothing here{record_only()} "
             "and asked GitHub nothing." + (begun_user_words(host) if found["user"] else ""))
    pids = found["pids"]
    if found["user"] and not found["units"]:
        if pids == []:
            words += (f" If you know the user is left from an earlier copy of this tool, your next step: remove it "
                      f"yourself first (sudo userdel {RUNNER_USER}; none of its processes runs now; its home stays, with "
                      f"anything in it or mounted in it, and this tool then says the step for it); then run the same "
                      f"command again. If it is someone else's user, this version cannot run on this computer: its "
                      f"runner's user must be named {RUNNER_USER}, and that name is taken here.")
        elif isinstance(pids, list):
            words += (f" {plural(len(pids), 'process')} of the user {RUNNER_USER} {'runs' if len(pids) == 1 else 'run'} "
                      "now, so no step here deletes that user.")
        else:
            words += (f" Whether a process of the user {RUNNER_USER} runs now could not be read ({pids}), so no step "
                      "here deletes that user.")
    if found["units"]:
        words += (" GitHub may still list a runner for the repository whose owner and name "
                  + ("that service's name carries" if len(found["units"]) == 1 else "each service's name carries")
                  + f" ({', '.join(unit_repo_words(u) for u, *_ in found['units'])}).")
    return (words + other_record(host) + " Your way out is by hand: the README's section "
            f"\"{README_MAKES_HEAD}\" ({README_MAKES}) lists every place this tool makes on a computer, and GitHub lists "
            "a repository's runners in its Settings, under Actions, then Runners")


def left_words(found: dict) -> str:
    """R210: uninstall --all's last line when what carries this tool's names stays, no record naming it, and some of
    it can still run: what is left, what of it runs or starts at a restart (read), and the runner GitHub may list."""
    things = ([f"the user {RUNNER_USER}"] if found["user"] else []) + [f"the runner service {u}" for u, *_ in found["units"]]
    words = ("this tool is not off this computer: this run left as it is what carries this tool's own names and no "
             f"record of this tool here names" + (f": {', '.join(things)}" if things else ""))
    if found["units"]:
        words += ". What can still run: " + "; ".join(f"the runner service {u}: {run}, and {boot}"
                                                     for u, run, boot, _ in found["units"])
        words += (". GitHub may still list a runner for the repository whose owner and name "
                  + ("that service's name carries" if len(found["units"]) == 1 else "each service's name carries")
                  + f" ({', '.join(unit_repo_words(u) for u, *_ in found['units'])}); this run could not ask GitHub, "
                  "as no record here names that repository. GitHub lists a repository's runners in its Settings, under "
                  "Actions, then Runners")
    pids = found["pids"]
    if found["user"] and isinstance(pids, list) and pids:
        words += (f". {plural(len(pids), 'process')} of the user {RUNNER_USER} "
                  f"{'runs' if len(pids) == 1 else 'run'} now")
    elif found["user"] and isinstance(pids, str):
        words += f". Whether a process of the user {RUNNER_USER} runs now could not be read ({pids})"
    if found["unread"]:
        words += f". Not read: {'; '.join(found['unread'])}"
    return (words + f". What this tool makes on a computer, to take off by hand, is in the README's section "
            f"\"{README_MAKES_HEAD}\" ({README_MAKES})")


def off_words(found: dict | None, aside: bool) -> str:
    """uninstall --all's off line (R136), and with what carries this tool's names that no record here names and none
    of which can still run (R210): said as read, never as not made by this tool."""
    if not found:
        return ("this tool is off this computer; what stayed was not made by this tool or its runner user, or holds "
                "what was not" + (", or is a record of this tool's that could not be read, kept for you" if aside else "")
                + ", named above with why each stayed")
    things = ([f"the user {RUNNER_USER}"] if found["user"] else []) + [f"the runner service {u} ({run}; {boot})"
                                                                     for u, run, boot, _ in found["units"]]
    return ("this tool is off this computer: nothing of this tool's names here runs now or starts when this computer "
            "restarts, as read. What stayed is named above with why each stayed; of it, this tool's record here does "
            f"not name: {'; '.join(things + found['more'])}")


def lost_all_stop(host: Host, rep: Report, found: dict) -> None:
    """R210: uninstall --all stops before any change while a runner service of this tool's form that no record here
    names can still run (runs now, starts at a restart, or either was not read), or a read did not answer: it would
    take the limits, the watch and the job hooks from that service and leave it running without them."""
    live = [u for u, _, _, lv in found["units"] if lv]
    if not live:
        rep.stop(lost_words(host, found))
        return
    words = lost_words(host, found).split(" Your way out is by hand")[0]
    line = "sudo systemctl disable --now " + " ".join(shlex.quote(u) for u in live)
    rep.stop(words + " This command would take the limits (the slice), the watch and the job hooks from "
             + ("that service" if len(live) == 1 else "those services") + " and leave "
             + ("it" if len(live) == 1 else "them") + " as "
             + ("it is" if len(live) == 1 else "they are") + ", so it stops here, before any change. Your next step, "
             "once GitHub shows that runner idle or gone (Settings, under Actions, then Runners): switch "
             + ("that service" if len(live) == 1 else "those services") + " off and keep "
             + ("it" if len(live) == 1 else "them") + f" off at a restart, as an administrator: {C0}{line}{C1}; then "
             f"run the same command again. If another account on this computer set this tool up, that service is "
             "theirs: the leave is run from that account, not from this one")


def lost_stop(host: Host, rep: Report, data: dict | None = None, alone: bool = False) -> bool:
    """R210: True when it stopped (what carries this tool's names here and its record does not name). A command that
    would send the person to setup stops on a runner service of this tool's form, or on the runner user with more of
    this tool's names beside it; setup (alone=True) stops on the runner user alone too, as it cannot take that user.
    Row R398: the record may stand in another home folder: that is said with the line that reads it there."""
    if host.system() == "Windows":
        there, why = left_on_windows(host)
        if there or why:
            rep.stop(f"{' and '.join(there)} is here, and this tool's record names no setup on this computer. Your next step: look at what it is; "
                     "if you do not need it, remove it." + other_record(host) if there else f"whether {why}. Run the same command again")
        elif moved_home(host)[0]:
            rep.warn(other_record(host).strip())
        return bool(there or why)
    found = lost_setup(host, load_state(host) if data is None else data)
    if found and not alone and not (found["units"] or found["more"] or found["unread"]):
        found = None  # the runner user alone: setup says what was read of it, and its step
    if found:
        rep.stop(lost_words(host, found))
    elif not alone and moved_home(host)[0]:
        rep.warn(other_record(host).strip())
    return bool(found)


def not_ours_user(host: Host) -> str:
    """R210: the runner user there and this tool's record not saying it made it: said from what was read."""
    found = lost_setup(host, load_state(host)) or {"user": True, "units": [], "more": [], "unread": [], "pids": None,
                                                     "live": False}
    if found["pids"] is None and found["user"]:
        try:
            found["pids"] = runner_pgrep(host)
        except PidsUnread as e:
            found["pids"] = str(e)
    return lost_words(host, found)


def runner_user_is_ours_or_absent(host: Host, rep: Report) -> bool:
    """R129 (rule 28): setup uses only a runner user it made, as its record here says; one it did not make, or a
    read that gave no answer, stops setup before any admin step."""
    kind, said = runner_user_state(host)
    if kind == "unread":
        rep.stop(f"could not read whether the user {RUNNER_USER} is on this computer ({said}): nothing is touched"
                 f"{record_only()}. "
                 + settle_first())
        return False
    if kind == "there" and not load_state(host).get("runner_user_made"):
        rep.stop(not_ours_user(host))
        return False
    home = f"/home/{RUNNER_USER}"
    if kind == "absent":
        # R167 (2026-11-24; R130): a home there with its user read absent (removed by hand, or by this tool with something left in it). A
        # new user of that name would be given that folder and what a job left in it (useradd keeps a folder that is
        # there). Read as you (a folder in /home), so before any admin step; nothing is touched.
        t = host.there(home)
        if t is not False:
            rep.stop(f"the folder {home} is here" + ("" if t else " (or could not be read, so it is not taken for "
                                                      "gone)") + f": {kept_home_why(host)}. Nothing is touched"
                     f"{record_only()}. A new "
                     f"user of that name would take over what is in it. "
                     + kept_home_next(host, "run the same command again"))
            return False
    return True


def ensure_runner_user(host: Host, rep: Report) -> bool:
    """G2.2: the runner's own user, in no group but its own, its home closed to others."""
    kind, said_ = runner_user_state(host)  # R172: getent's exit code, never id's words
    if kind == "unread":
        rep.stop(f"could not read whether the user {RUNNER_USER} is on this computer ({said_}): nothing more is "
                 "made. Your next step: settle what it says first; then run the same command again")
        return False
    if kind == "absent":
        # Change 4: before useradd, what a gone user of this name scheduled; a new user would run it. Read as root
        # (the spool folders are closed to the person), so here, after the one admin ask, never in the first steps.
        found, unread = left_schedules(host)
        if unread and os_release_id(host) not in SPOOLS:
            # 2026-11-24: never "none" on the third answer, said in a line of its own. A
            # layout this tool does not know cannot be settled by any step, so it is said and setup goes on (rule 7)
            rep.warn(f"not read: {unread[0]}. What an earlier user named {RUNNER_USER} left there (a crontab, an at "
                     "job) would run as the user setup makes now; this matters only where a user of that name was on "
                     "this computer before")
        elif unread:
            rep.stop(f"could not read what a user named {RUNNER_USER} left scheduled ({'; '.join(unread)}): the user "
                     "is not made, since a new user of that name would run it. " + settle_first())
            return False
        if found:
            then = "then run the same command again"
            steps = schedules_steps(found)
            rep.stop(f"the user {RUNNER_USER} is not on this computer, and it left {schedules_words(found)}. Nothing "
                     "more is made. " + (f"Your next step: remove them first: {steps}; {then}" if kept_home_made(host)
                     else f"This tool's record does not say it made a user of that name. If you know they are left "
                     f"from this tool's runner, your next step: remove them first: {steps}; {then}. If they are "
                     "something else of yours, they are yours: setup goes on once they are no longer there, removed "
                     "as above or moved away (the crontab is a file you can move out of that folder; an at job's "
                     "commands are shown by at's -c option with its number, to keep before it is removed); "
                     f"{then}"))
            return False
        # R301: what is about to be made is written before it is made, with a mark the user itself will carry; an earlier
        # setup's mark is used again, as its own useradd may still be at work
        known = load_state(host)
        now = host.now()
        begun = known.setdefault("begun", {}).setdefault("user", {
            "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mark": f"{USER_MARK} {now.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(4)}"})
        save_state(host, known)
        journal(host, "useradd", RUNNER_USER)
        rc, out = sudo(host, ["useradd", "--create-home", "--user-group", "--shell", "/bin/bash", "--comment",
                              begun["mark"], RUNNER_USER])
        if rc != 0:
            known = load_state(host)
            if not late(out) and begun_user(host, known) == "not made":  # it answered, and no user is there
                begun_away(known, "user")
                save_state(host, known)
            rep.stop(f"could not make the user {RUNNER_USER}: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
            return False
        known = load_state(host)  # R129 (rule 28): a user this tool made is recorded; only a recorded one is removed
        known["runner_user_made"] = True
        begun_away(known, "user")  # R301: in the one write
        known.pop("runner_home_left", None)  # R222: the home an earlier leave kept was not there for useradd
        save_state(host, known)
        rep.ok(f"made the user {RUNNER_USER}")
    elif not load_state(host).get("runner_user_made"):
        rep.stop(not_ours_user(host))
        return False
    else:
        rep.ok(f"the user {RUNNER_USER} is there already (made by this tool, as its record here says)")
    rc, out = host.run(["id", "-nG", RUNNER_USER])
    if late(out):  # R266: never "in other groups" from an id that gave no answer
        rep.stop(late_words(f"id, asked for the groups of {RUNNER_USER} (id -nG),", out, "so they were not read: nothing "
                            "more is made") + ". " + settle_first())
        return False
    groups = set(words_of(out)) if rc == 0 else set()
    extra = groups - {RUNNER_USER}
    if rc != 0 or extra & ADMIN_LIKE_GROUPS or extra:
        rep.stop(f"{RUNNER_USER} is in other groups ({', '.join(sorted(extra)) or answer_or_words(out)}): a runner user must be "
                 "in its own group only, never one that gives admin rights. Settle what it says, then run the same command again: what was done is read back, never done twice")
        return False
    home = f"/home/{RUNNER_USER}"
    journal(host, "chmod", f"0750 {home}")
    sudo(host, ["chmod", "0750", home])
    rc, out = sudo(host, ["stat", "-c", "%a", home])
    if late(out):  # R266: never "not closed to others" from a stat that gave no answer
        rep.stop(late_words(f"stat, asked who may enter {home},", out, "so it was not read back: nothing more is made")
                 + ". " + settle_first())
        return False
    if rc != 0 or out.strip(BLANKS) != "750":
        rep.stop(f"the runner's home {home} is not closed to others (mode {answer_or_words(out)}). Settle what it says, then run the same command again: what was done is read back, never done twice")
        return False
    rep.ok(f"{RUNNER_USER}: in its own group only, no admin rights, its home closed to others (750)")
    return True


def home_unread(host: Host) -> str:
    """Row R399: "" where who may enter the home folder was read, else the words that name the folder and the system's answer.
    Not asked on Windows, where setup reads no such thing."""
    if host.system() == "Windows" or host.mode_of(host.home()) is not None:
        return ""
    return f"who may enter your home folder {host.home()} could not be read ({there_or_why(host.home(), follow=True)[1] or 'no answer'})"


def check_persons_home(host: Host, rep: Report) -> bool:
    """G2.2: the person's own files are not reachable from the runner user."""
    unread = home_unread(host)
    if unread:  # R399: until 0.2.0 one warning, and setup went on
        rep.stop(f"{unread}, so whether a job here could read your files is not known. {nothing_changed()}. Your next step: settle that first "
                 "(your account must be able to read who may enter that folder); then run the same command again")
        return False
    mode = host.mode_of(host.home())
    if mode & 0o005:
        rep.need(f"your home folder can be entered by every user of this computer (mode {mode:o}), so a job could "
                 f"read your files: run {C0}chmod 750 {shlex.quote(host.home())}{C1} first; then setup again")
        return False
    rep.ok(f"your home folder is closed to other users (mode {mode:o})")
    return True


def runner_release(gh: GitHub, repo: str, host: Host, rep: Report) -> dict | None:
    """G2.3: the runner for this OS and architecture, and its checksum from two places that must agree."""
    arch = ARCH.get(host.machine().lower())
    system = {"Linux": "linux", "Darwin": "osx", "Windows": "win"}.get(host.system())
    s, d = gh.api("GET", f"repos/{repo}/actions/runners/downloads")
    pick = [x for x in (d if s == 200 and isinstance(d, list) else []) if x.get("os") == system
            and x.get("architecture") == arch]
    if s != 200 or not isinstance(d, list):  # R230: a list that was not read offers nothing and refuses nothing
        rep.stop(f"could not read GitHub's list of runners to download ({code_said(s, gh)}): " + github_next(s, repo, gh=gh))
        return None
    if not d:  # R356: a list that names no computer at all says nothing about this one
        s, runs = gh.api("GET", f"repos/{repo}/actions/runs?per_page=10")
        n = runs.get("total_count") if s == 200 and isinstance(runs, dict) and isinstance(runs.get("workflow_runs"), list) else None
        n = n if isinstance(n, int) and not isinstance(n, bool) else None
        if n == 0 and not runs["workflow_runs"]:  # R386: seen: GitHub gives the list only after a repository's first run
            rep.stop(f"GitHub's list of runners to download for {repo} came back empty, and GitHub lists no run of this "
                     "repository. GitHub was seen to give that list only after a repository's first run (seen 2026-12-23). "
                     f"Nothing was downloaded. Next: {C0}look {repo} --start-test{C1}, which makes one small run that runs on "
                     "no machine; then setup again. If the list is still empty after that test, the cause is not known to this "
                     "tool: open an issue on this project, with no keys or tokens in it")
            return None
        unread = "" if n is not None else f" (whether the repository has ever had a run could not be read: {code_said(s, gh)})"
        rep.stop(f"GitHub's list of runners to download for {repo} came back empty: it names no computer at all, so this "
                 f"is GitHub's answer for that repository, not a fact about this computer{unread}. Nothing was downloaded. Run setup "
                 "again later; if it stops the same way, the cause lies with GitHub for that "
                 "repository and is not known to this tool: open an issue on this project, with no keys or tokens in it")
        return None
    if not pick:
        rep.stop(f"GitHub's list of runners was read and offers none for {system} {arch}: there is no runner of GitHub's "
                 "for this computer, so there is no step to take here. Nothing was downloaded")
        return None
    rel = pick[0]
    # R195: the whole name is the archive's form (it is joined to this tool's folder), and its version is read from it
    name = rel.get("filename") if isinstance(rel.get("filename"), str) else ""
    m = re.search(r"-(\d+\.\d+\.\d+)\.(?:tar\.gz|zip)$", name) if re.fullmatch(RUNNER_ARCHIVE, name) else None
    if not m or not re.fullmatch(r"[0-9a-f]{64}", rel.get("sha256_checksum") or ""):
        rep.stop("GitHub's runner download list is not in the shape this tool knows: nothing was downloaded. Run the same command again later; if it stops here again, do not go on: open an issue on this tool's repository with this line")
        return None
    version = m.group(1)
    s, notes = gh.api("GET", f"repos/actions/runner/releases/tags/v{version}")
    key = f"{system}-{arch}"
    if s != 200:  # R377: never "carry no checksum" of notes that were not read
        rep.stop(f"could not read the release notes of runner {version} on GitHub ({code_said(s, gh)}), where its second "
                 "checksum is: nothing was downloaded. " + github_next(s, "actions/runner", gh=gh))
        return None
    mm = re.search(rf"<!-- BEGIN SHA {re.escape(key)} -->([0-9a-f]{{64}})<!-- END SHA {re.escape(key)} -->",
                   (notes or {}).get("body") or "")
    if not mm:
        rep.stop(f"the release notes of runner {version} carry no checksum for {key}: nothing was downloaded. Run the same command again later; if it stops here again, do not go on: open an issue on this tool's repository with this line")
        return None
    if mm.group(1) != rel["sha256_checksum"]:
        rep.stop(f"the two checksums GitHub publishes for runner {version} ({key}) disagree: nothing was downloaded. Run the same command again later; if it stops here again, do not go on: open an issue on this tool's repository with this line")
        return None
    rep.ok(f"runner {version} for {key}; its checksum is the same in GitHub's download list and its release notes")
    return {"version": version, "filename": rel["filename"], "url": rel["download_url"], "sha256": mm.group(1)}


def sha256_file(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def unpack_runner(host: Host, rel: dict, folder: str, rep: Report, repo: str | None = None) -> bool:
    """G2.3, G2.4: downloaded, checked, then unpacked fresh into the runner's own folder, never copied.
    R127/R128 (rule 28): the copy that is checked is the copy that is used. Root copies the download into a folder of
    root's own, checks its checksum there, takes the dependency script out there and runs it from there; the runner
    user unpacks from that same read-only copy. Every step in the runner user's home is done as the runner user."""
    there = root_test(host, folder)  # R167: the marked read; a read with no answer stops here too
    if there is None:
        rep.stop(f"whether {folder} exists could not be read (as {RUNNER_USER}"
                 f"{'; ' + test_why(folder) if test_why(folder) else ''}): nothing was changed. Run the same "
                 "command again")
        return False
    if there:
        rep.stop(f"{folder} exists already: a runner for this repository is set up here, or a removal was not "
                 f"finished; nothing was changed. {C0}uninstall {repo_word(repo)}{C1} finishes a removal that was not finished; then "
                 "setup again")
        return False
    ensure_state_dir(host)
    tmp = os.path.join(host.state_dir(), rel["filename"])
    journal(host, "download", rel["url"])
    try:
        host.fetch_to(rel["url"], tmp)
        got = sha256_file(tmp)
    except Exception as e:  # noqa: BLE001
        rep.stop(f"could not download the runner: {e}. Run the same command again; if it stops here again, the answer named here is the reason")
        return False
    if got != rel["sha256"]:
        os.remove(tmp)
        rep.stop(f"the downloaded runner's checksum is not the one GitHub publishes: deleted, nothing installed. Run the same command again later; if it stops here again, do not go on: open an issue on this tool's repository with this line")
        return False
    rep.ok(f"downloaded {rel['filename']}, checksum checked")
    try:
        return unpack_from_roots_copy(host, rel, tmp, folder, rep)
    finally:
        os.remove(tmp)


ROOTS_COPY_RE = r"/tmp/minions-download\.[A-Za-z0-9]{8}"


def begun_download_away(host: Host) -> str:
    """R300: root's own folder for the download, left by a setup that was cut or that had a late step in it (which may
    have read from it): the record names it, and it goes before another is made, or when this tool leaves. Only a path of
    the exact form that setup's mktemp gives; rm follows no link and stays on one file system. "" when it is gone; or,
    R309, why it stays, with the step: something is mounted in it, or that could not be read."""
    d = (load_state(host).get("begun") or {}).get("download")
    if not d:
        return ""
    if isinstance(d, str) and re.fullmatch(ROOTS_COPY_RE, d):
        m, why = mounts_inside(host, d, itself=True)
        if why:
            return (f"could not read whether a disk or a folder is mounted in {d}, root's own folder for a download ({why}), "
                    "so it was not deleted. " + settle_first())
        if m:
            return (f"a disk or a folder is mounted in {d}, root's own folder for a download ({mounted_names(m)}), so it was not "
                    f"deleted. Your next step: take it away first, which deletes nothing in it: {umount_step(m)}; then run the "
                    "same command again")
        journal(host, "delete", d)
        sudo(host, ["rm", "-rf", "--one-file-system", d])
    known = load_state(host)
    begun_away(known, "download")
    save_state(host, known)
    return ""


def unpack_from_roots_copy(host: Host, rel: dict, tmp: str, folder: str, rep: Report) -> bool:
    stays = begun_download_away(host)
    if stays:
        rep.stop(stays)
        return False
    rc, made = sudo(host, ["mktemp", "-d", "/tmp/minions-download.XXXXXXXX"])
    d = made.strip(BLANKS)
    if rc != 0 or not re.fullmatch(ROOTS_COPY_RE, d):
        rep.stop(f"could not make a folder of root's own for the download ({tail(made)}): nothing unpacked. Settle what "
                 "it says, then run the same command again")
        return False
    known = load_state(host)
    known.setdefault("begun", {})["download"] = d
    save_state(host, known)
    tgz = f"{d}/runner.tgz"
    journal(host, "unpack", folder)
    try:
        rc, out = sudo(host, ["install", "-o", "root", "-g", "root", "-m", "0644", tmp, tgz])
        if rc == 0:
            rc, out = sudo(host, ["sha256sum", tgz])
        if late(out):  # R266: a copy or a checksum that gave no answer is not a wrong checksum
            rep.stop(late_words("root's copy of the download, or its checksum (install, then sha256sum),", out,
                                "so the copy was not checked: nothing unpacked") + ". " + settle_first())
            return False
        if rc != 0 or not out.startswith(rel["sha256"]):
            rep.stop("root's copy of the download does not have the checked checksum: nothing unpacked. Run the same "
                     "command again later; if it stops here again, do not go on: open an issue on this tool's repository with this line")
            return False
        # The folder stays root's; 0711 lets the runner user read the one file it is told the name of, never write.
        steps = [(sudo, ["chmod", "0711", d], "root's folder for the download"),
                 (as_runner, ["install", "-d", "-m", "0700", RUNNERS_HOME.rstrip("/")], "runners folder"),
                 (as_runner, ["install", "-d", "-m", "0700", folder], "the runner's folder")]
        for how, argv, what in steps:
            rc, out = how(host, argv)
            if rc != 0:
                rep.stop(f"could not make {what}: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
                return False
        rc, out = as_runner(host, ["tar", "xzf", tgz, "-C", folder])
        if rc != 0:
            rep.stop(f"could not unpack the runner: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
            return False
        rep.ok(f"unpacked fresh into {folder}, with its own work folder")
        run_dependencies(host, tgz, f"{d}/root", rep)
        return True
    finally:
        stays = begun_download_away(host)
        if stays:
            rep.warn(stays)


def package_list(host: Host) -> dict[str, str] | None:
    """R139: the system's installed packages, read only, as you (no admin rights), each with its version
    (R186: a package already there can be moved to a newer version; versions of one name on two architectures are
    kept together). None: not read."""
    for argv in (["dpkg-query", "-W", "-f", "${db:Status-Status} ${Package} ${Version}\n"],
                 ["rpm", "-qa", "--qf", "installed %{NAME} %{VERSION}-%{RELEASE}\n"]):
        if host.which(argv[0]):
            rc, out = host.run(argv, timeout=120)
            if rc != 0:
                return None
            seen: dict[str, set[str]] = {}
            for x in lines_of(out):
                w = words_of(x)
                if len(w) in (2, 3) and w[0] == "installed":
                    seen.setdefault(w[1], set()).update(w[2:])
            return {n: " and ".join(sorted(v)) for n, v in seen.items()}
    return None


def record_packages(host: Host, before: dict[str, str] | None,
                    after: dict[str, str] | None, over: bool = False) -> tuple[list[str], list[tuple[str, str, str]]] | None:
    """R139: what was added to the system while the runner's dependency script ran (a list before and a list after
    tell what was added in that time, not who added it), kept in this tool's notes (and so, through the journal, in
    your record) for the census when the tool leaves; never removed by this tool. None: not read. A list not read at
    one setup stays said even when a later setup reads one: an error is never an absence. R186: the lists are
    compared by name and version, so a package already there that moved to another version is kept too, with its
    version before and after (the first before and the latest after, over every setup).
    R301: `over` takes away, in the same write, the beginning this setup wrote before it started the script."""
    known = load_state(host)
    if over:
        begun_away(known, "packages")
    if before is None or after is None:
        known["dependency_packages_unread"] = True
        save_state(host, known)
        journal(host, "packages", "the system's package list could not be read before and after the dependency script")
        return None
    added = sorted(set(after) - set(before))
    changed = [(n, before[n], after[n]) for n in sorted(set(after) & set(before))
               if before[n] and after[n] and before[n] != after[n]]
    known["dependency_packages"] = sorted(set(known.get("dependency_packages") or []) | set(added))
    if changed or "dependency_packages_changed" in known:
        kept = dict(known.get("dependency_packages_changed") or {})
        for n, b, a in changed:
            kept[n] = [kept[n][0] if n in kept else b, a]
        known["dependency_packages_changed"] = kept
    save_state(host, known)
    journal(host, "packages", "added to the system while the runner's dependency script ran: "
            + (", ".join(added) or "none"))
    if changed:
        journal(host, "packages", "changed version while the runner's dependency script ran: " + versions_said(changed))
    return added, changed


def versions_said(changed) -> str:
    """R186: each package whose version changed, with its version before and after."""
    pairs = changed.items() if isinstance(changed, dict) else ((n, (b, a)) for n, b, a in changed)
    return ", ".join(f"{n} from {b} to {a}" for n, (b, a) in sorted(pairs))


def run_dependencies(host: Host, tgz: str, d: str, rep: Report) -> None:
    """R127 (rule 28): the runner's dependency script runs as root from root's own checked copy of the download,
    taken out into a folder only root can enter; never the copy in the runner's folder, which a job could rewrite.
    R139 (rule 8): the system's package list is read before and after it, and what it added is recorded and said."""
    script = f"{d}/bin/installdependencies.sh"
    journal(host, "dependencies", f"{script} (from root's checked copy)")
    rc, out = sudo(host, ["install", "-d", "-o", "root", "-g", "root", "-m", "0700", d])
    if rc == 0:
        rc, out = sudo(host, ["tar", "xzf", tgz, "-C", d, "--wildcards", "*bin/installdependencies.sh"])
    if rc != 0:  # the script never started: it added nothing, and there is nothing to read or record
        rep.warn(f"the runner's own dependency script did not start: {tail(out)}; it added nothing to the system")
        return
    before = package_list(host)
    known = load_state(host)  # R301: written before the script starts; one an earlier setup left stays, with its time
    earlier = begun_packages(known)
    if not earlier:
        known.setdefault("begun", {})["packages"] = {"at": host.now().strftime("%Y-%m-%dT%H:%M:%SZ")}
        save_state(host, known)
    # R302: the one step that runs a package manager, and it asks nothing (seen 2026-12-13: a package's question was drawn
    # where nobody sees it, and the step never ended); each package takes its own default answer
    rc, out = sudo(host, ["env", "DEBIAN_FRONTEND=noninteractive", "bash", script], timeout=900)
    if late(out):  # R301: it may still add packages, so no list read now is what it added: the beginning stays
        rep.warn(f"the runner's own dependency script did not finish: {tail(out)}; it may add system packages, which stay "
                 "on this computer when this tool leaves; which it added is not known")
        return
    got = (record_packages(host, before, package_list(host), not earlier) if before is not None
           else record_packages(host, None, None, not earlier))
    if got is None:
        what = ("it may add system packages, which stay on this computer when this tool leaves; which were added "
                "while it ran could not be read here")
    else:
        added, changed = got
        if not changed:
            what = (f"these system packages were added while it ran: {', '.join(added)}; they stay on this computer "
                    "when this tool leaves, because another program may come to use them" if added else
                    "no system packages were added while it ran")
        else:  # R186: a package already there that moved to another version is said beside the added ones
            what = ((f"these system packages were added while it ran: {', '.join(added)}" if added else
                     "no system packages were added while it ran")
                    + f"; these changed version while it ran: {versions_said(changed)}; "
                    + ("they stay on this computer, at those versions, when this tool leaves" if added else
                       "they stay at those versions when this tool leaves")
                    + ", because another program may come to use them")
    if earlier:  # R301
        what += (f"; an earlier setup began that script at {earlier} and ended before what it added was read, so there may "
                 "be more")
    if rc != 0:
        rep.warn(f"the runner's own dependency script did not finish: {tail(out)}; {what}")
    else:
        rep.ok(f"the runner's own dependency script ran (from root's checked copy of the download); {what}")


def registration_token(gh: GitHub, host: Host, repo: str) -> tuple[str | None, str]:
    """GitHub's token for one registration, or None and the stop's words. Asked for in this one place, on every system."""
    asked = ""
    for wait in (5, 15, 0):
        s, d = gh.api("POST", f"repos/{repo}/actions/runners/registration-token")
        if answer_kind(s, gh) != "none":  # R378: an answer, a call out of time or one never sent decides at once
            break
        if wait:  # nothing answered: one silent moment is no reason to stop half-way; an earlier token, if GitHub made
            host.sleep(wait)  # one, was never read, and GitHub lets it lapse within the hour
        else:
            asked = ", asked three times"
    token = d.get("token") if s in (200, 201) and isinstance(d, dict) else None
    return (token, "") if token else (None, f"GitHub gave no registration token ({code_said(s, gh)}{asked}). "
                                      + github_next(s, repo, gh=gh))


def register(gh: GitHub, host: Host, repo: str, folder: str, name: str, labels: list[str], rep: Report) -> bool:
    """G2.5, G2.6, G2.7, G2.11: registered to this one repository with only our labels; the token by stdin."""
    token, why = registration_token(gh, host, repo)
    if not token:
        rep.stop(why)
        return False
    journal(host, "register", f"{repo} as {name} with labels {','.join(labels)}")
    url = f"https://github.com/{repo}"
    # R143: an environment built by name (RUNNER_ENV); nothing of the person's shell crosses into config.sh
    rc, out = as_runner(host, [*RUNNER_ENV, "bash", "-c", CONFIG_SCRIPT, "minions-config", folder, url, name,
                               ",".join(labels)], input=token + "\n")
    out = mask(out, token)
    token = None  # dropped (INV2)
    if rc != 0:
        rep.stop(f"the runner's configuration failed: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
        return False
    rep.ok(f"registered to {repo} only, as {name}, labels {', '.join(labels)} (no default labels)")
    return True


def lock_credentials(host: Host, folder: str, rep: Report) -> bool:
    """G2.8: the runner writes .credentials and .runner as 664; they become 600, read back."""
    files = [f"{folder}/.credentials", f"{folder}/.runner", f"{folder}/.credentials_rsaparams"]
    journal(host, "chmod", "0600 credential files")
    as_runner(host, ["chmod", "0600"] + files)  # R128: the runner's own files, as the runner user (rule 28)
    rc, out = as_runner(host, ["stat", "-c", "%a %U %n"] + files)
    if late(out):  # R266: never "not its own only" from a stat that gave no answer
        rep.stop(late_words("stat, asked who may read the runner's credential files,", out, "so they were not read "
                            "back: nothing more is made") + ". " + settle_first())
        return False
    rows = [words_of(x, 2) for x in lines_of(out) if x.strip(BLANKS)]
    if rc != 0 or len(rows) != 3 or any(r[0] != "600" or r[1] != RUNNER_USER for r in rows):
        rep.stop(f"the runner's credential files are not its own only: {tail(out, 3)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
        return False
    rep.ok(f"the credential files are 600, owned by {RUNNER_USER}, read back")
    return True


SWAP_MAX_FILE = f"/sys/fs/cgroup/{SLICE}/memory.swap.max"


def swap_cap_read(host: Host) -> tuple[str, str]:
    """R94: whether this computer holds jobs out of swap, read from the running slice itself, never from what was
    written: ("kept", line), ("not kept", line) or ("unread", line). Only "kept" is ever said or recorded as kept."""
    v = host.read(SWAP_MAX_FILE)
    after = ("A job that outgrows its cap here may run slowly through swap, with your disk, instead of failing by "
             "name. Next step: none for jobs to run; doctor says this each time it reads it")
    if v is None:
        return "unread", (f"could not read whether jobs are kept out of swap: {SWAP_MAX_FILE} is not there (this "
                          "computer does not count swap for each group of processes, or the slice is not running). "
                          + after)
    if v.strip(BLANKS) == "0":
        return "kept", "jobs are kept out of this computer's swap, read back from the running slice"
    return "not kept", (f"this computer did not keep jobs out of swap: the running slice reads {v.strip(BLANKS)} for its swap "
                        "cap, not 0. " + after)


def say_swap_cap(host: Host, rep: Report) -> bool:
    kind, line = swap_cap_read(host)
    (rep.ok if kind == "kept" else rep.warn)(line)
    return kind == "kept"


def change_limits(host: Host, repo: str, known: dict, lim: dict, rep: Report) -> int:
    """R92 (G7.8): `setup <repo> --limits` on a runner already set up here rewrites the slice only, reads it back from
    systemd and records it. Nothing else is touched: the runner, its registration and a job running now go on, and
    a running job is held to the new limits from now on."""
    path = f"/etc/systemd/system/{SLICE}"
    journal(host, "write", f"{path} (new limits)")
    rc, out = root_file(host, path, slice_text(lim))
    if rc != 0:
        rep.stop(f"could not write {path}: {tail(out)}. The limits are as they were. Settle what it says, then run "
                 "the same command again")
        return rep.code()
    sudo(host, systemctl("daemon-reload"))
    rc, out = host.run(systemctl("show", SLICE, "-p", "CPUQuotaPerSecUSec", "-p", "MemoryMax", "-p", "MemoryHigh",
                                 "-p", "MemorySwapMax"))
    if late(out):  # R266: never "not in force" from a systemctl that gave no answer; nothing recorded on it
        rep.stop(late_words(f"{SLICE} was written; systemctl, asked what systemd holds for it,", out, "so whether the "
                            "new limits are in force was not read, and they are not recorded") + ". "
                 + settle_first("run the same command again; doctor says what systemd holds"))
        return rep.code()
    got = dict(x.split("=", 1) for x in lines_of(out) if "=" in x)
    want = {"CPUQuotaPerSecUSec": f"{lim['cores']}s", "MemoryMax": str(lim["MemoryMax"]),
            "MemoryHigh": str(lim["MemoryHigh"])}
    if "MemorySwapMax" in lim:
        want["MemorySwapMax"] = str(lim["MemorySwapMax"])
    off = [f"{k}={as_read(got.get(k))}" for k, v in want.items() if got.get(k) != v]
    if off:
        rep.stop(f"{SLICE} was written but systemd reads {', '.join(off)}: the new limits are not in force. Run the "
                 "same command again; doctor says what differs")
        return rep.code()
    keep = ("cores", "pct", "CPUQuota", "MemoryHigh", "MemoryMax", "MemorySwapMax")
    known["runners"][repo]["limits"] = {k: lim[k] for k in keep if k in lim}
    if say_swap_cap(host, rep):
        known["runners"][repo]["limits"]["swap_kept"] = True
    save_state(host, known)
    rep.ok(f"the limits of {repo}'s runner are changed, read back from systemd: {limits_in_words(lim).split(';')[0]}. "
           "Nothing else was touched; a job running now goes on, held to these limits from now on")
    return rep.code()


def install_service(host: Host, folder: str, unit: str, survey_: dict, rep: Report,
                    limits: dict | None = None) -> str | None:
    """G2.9, R127 (rule 28: root runs only what root owns): the runner's unit is written by this tool as root's own
    file, never by the runner's svc.sh run as root; what goes in the runner's folder is done as the runner user;
    then our drop-in and slice, read back."""
    if not re.fullmatch(UNIT_RE, unit):
        rep.stop(f"the runner's unit name {unit!r} is not one this tool writes: nothing is touched. Check the "
                 "runner's name and folder name (letters, digits, dot, dash, underscore), then run the same command again")
        return None
    there = root_test(host, unit_path(unit))
    if there is None:  # R267: a read with no answer is never a unit that is there
        rep.stop(f"whether a unit named {unit} is already on this computer could not be read"
                 f"{in_words(test_why(unit_path(unit)))}: nothing is touched. Run the same command again")
        return None
    if there:
        rep.stop(f"a unit named {unit} is already on this computer, and this setup did not write it: nothing is "
                 "touched. Settle what it is, then run the same command again")
        return None
    journal(host, "write unit", unit)
    for argv, what in ((["cp", f"{folder}/bin/runsvc.sh", f"{folder}/runsvc.sh"], "the runner's service script"),
                       (["chmod", "0755", f"{folder}/runsvc.sh"], "the runner's service script"),
                       (["tee", f"{folder}/.service"], "the runner's own note of its unit")):
        rc, out = as_runner(host, argv, input=unit + "\n" if argv[0] == "tee" else None)
        if rc != 0:
            rep.stop(f"could not write {what} as the runner user: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
            return None
    rc, out = root_file(host, unit_path(unit), unit_text(folder, unit))
    if rc != 0:
        rep.stop(f"could not write {unit_path(unit)}: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
        return None
    limits = limits or slice_limits(survey_)
    journal(host, "write", f"/etc/systemd/system/{SLICE} and {unit}.d/{DROPIN}")
    for path, text in ((f"/etc/systemd/system/{SLICE}", slice_text(limits)),
                       (f"/etc/systemd/system/{unit}.d/{DROPIN}", dropin_text(folder))):
        sudo(host, ["install", "-d", "-o", "root", "-g", "root", "-m", "0755", os.path.dirname(path)])
        rc, out = root_file(host, path, text)
        if rc != 0:
            rep.stop(f"could not write {path}: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
            return None
    for argv in (systemctl("daemon-reload"), systemctl("enable", unit), systemctl("start", unit)):
        if argv == systemctl("enable", unit):  # R190: what systemd parsed of the runner's unit, before it is turned on
            parsed, why, own = unit_as_meant(host, unit, runner_meant(folder))
            if parsed == "differ":
                rep.stop(unit_not_as_written("the runner's unit", unit, why, "; it was not turned on"))
                return None
            if own:
                rep.warn(own_entries_line(unit, own))
            if parsed == "unread":
                rep.warn(f"what systemd made of the runner's unit could not be read ({why}); status reads it again")
        journal(host, " ".join(argv))
        rc, out = sudo(host, argv)
        if rc != 0:
            rep.stop(f"{' '.join(argv)} failed: {tail(out)}. Settle what it says, then run the same command again: "
                     "what was done is read back, never done twice")
            return None
    rc, out = host.run(systemctl("show", unit, "-p", "Slice", "-p", "Nice", "-p", "CPUWeight", "-p", "Restart",
                                  "-p", "Wants", "-p", "UnitFileState", "-p", "User", "-p", "OOMPolicy"))
    if late(out):  # R266: the service is started; a read-back that gave no answer is never "not as written", and
        # the started service goes on to be recorded and watched, so nothing this setup started is left unknown
        rep.warn(late_words(f"boot service {unit} was written, enabled and started; systemctl, asked what systemd holds "
                            "for it,", out, "so it was not read back. Doctor reads it back"))
        return unit
    got = dict(x.split("=", 1) for x in lines_of(out) if "=" in x)
    want = {"Slice": SLICE, "Nice": "10", "CPUWeight": "50", "Restart": "on-failure", "UnitFileState": "enabled",
            "User": RUNNER_USER, "OOMPolicy": "continue"}
    bad = [f"{k}={as_read(got.get(k))}" for k, v in want.items() if got.get(k) != v]
    if "network-online.target" not in got.get("Wants", ""):
        bad.append("Wants has no network-online.target")
    if bad:
        rep.stop(f"the runner's service is not as written: {', '.join(bad)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
        return None
    rc, out = host.run(systemctl("show", SLICE, "-p", "CPUQuotaPerSecUSec", "-p", "MemoryMax"))
    rep.ok(f"boot service {unit}: enabled, in {SLICE} ({limits['CPUQuota']} CPU, memory at most "
           f"{gb(int(limits['MemoryMax']))}), nice 10, restarts on failure, after the network; read back")
    return unit


def both_sides(gh: GitHub, host: Host, repo: str, name: str, unit: str, labels: list[str], rep: Report,
               wait_s: int = 90, poll_s: float = 5) -> bool:
    """G2.10: GitHub lists the runner online and idle, with only our labels (G2.11), and the service is active."""
    seen = "not listed"
    left = wait_s
    while True:
        s, d = gh.api("GET", f"repos/{repo}/actions/runners?per_page=100")
        mine = [r for r in ((d or {}).get("runners", []) if s == 200 else []) if r.get("name") == name]
        seen = seen if s == 200 else f"not known: its list could not be read ({answer_told(s, gh)})"  # R353
        rc, active = host.run(systemctl("is-active", unit))
        active = answer_or_words(active) if rc != 0 and not active.strip(BLANKS) else active.strip(BLANKS)
        if mine:
            r = mine[0]
            got = sorted(x.get("name") for x in r.get("labels", []))
            if got != sorted(labels):
                rep.stop(f"GitHub lists {name} with labels {', '.join(got)}: only ours ({', '.join(labels)}) are "
                         "allowed, so no job asking for self-hosted can land on it. Your next step: remove the other "
                         "labels from it on GitHub first (the repository's Settings, then Actions, then Runners); then "
                         "run the same command again")
                return False
            seen = f"{r.get('status')}, {'busy' if r.get('busy') else 'idle'}"
            if r.get("status") == "online" and not r.get("busy") and active == "active":
                rep.ok(f"both sides: GitHub lists {name} online and idle with only our labels; the service is active")
                data = load_state(host)  # R85: an offline record from before it came online is over
                rec = (data.get("runners") or {}).get(repo) or {}
                if rec.pop("offline_since", None) is not None:
                    rec.pop("offline_slept_s", None)
                    save_state(host, data)
                return True
        if left <= 0:
            break
        if left == wait_s:  # G8.6: the deadline is said once the command really waits
            rep.ok(f"waiting for GitHub to list {name} online and idle, until "
                   f"{(host.now() + dt.timedelta(seconds=wait_s)).strftime('%H:%M:%SZ')} at the latest")
        host.sleep(poll_s)
        left -= poll_s
    rep.wait(f"GitHub says {name} is {seen}; the service is {active or 'not read'}. Run {C0}look {repo}{C1} later, or "
             "check the service's log")
    return False


def one_repository_here(host: Host, repo: str, rep: Report) -> bool:
    """G7.6: version 0.1.0 serves one repository per computer, says so at setup, and holds it: a second repository's
    setup changes nothing while this tool's record names another one here."""
    data = load_state(host)
    others = sorted(r for r in {**(data.get("setting_up") or {}), **(data.get("runners") or {})} if r != repo)
    if others:
        rep.stop(f"this computer already serves {others[0]}, and this version serves one repository per computer, so "
                 f"nothing was changed{record_only()}. To serve {repo} here instead, run {C0}uninstall {others[0]}{C1} "
                 "first, then "
                 f"{C0}setup {repo}{C1} again")
        return False
    rep.ok(f"this version serves one repository per computer: here, {repo}")
    return True


SYSTEMD_RUN_DIR = "/run/systemd/system"  # systemd's own test that it runs this computer (sd_booted)


def systemd_runs_here(host: Host) -> bool | None:
    """Row R155 (rule 11, THE FLOOR IS CHECKED): `systemctl` on the PATH does not mean systemd runs this computer (a
    container, Linux inside Windows without it). systemd's own test: its run folder is there. True, False, or None
    when it could not be told; only a seen False is a "no" (rule 11: any other answer is not a "no")."""
    return host.there(SYSTEMD_RUN_DIR)


def no_systemd_words(where: str) -> str:
    return (f"systemd does not run this computer: systemctl is here, but {SYSTEMD_RUN_DIR} is not (a container, or "
            "Linux inside Windows with systemd not turned on). This version sets up a runner only on a Linux computer "
            f"that systemd runs. {where} Your next step: run this tool on such a computer; in Linux inside Windows, "
            f"systemd is turned on by systemd=true under [boot] in /etc/wsl.conf, then {C0}wsl --shutdown{C1} in Windows")


@where_set_up
@record_guard
def setup(repo: str, host: Host | None = None, gh: GitHub | None = None, out=None,
          interactive: bool | None = None, limits: tuple[int, int] | None = None, beside_live: bool = False,
          updates: bool = False) -> int:
    host = host or Host()
    gh = gh or GitHub(host)
    rep = Report(out)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        rep.stop(f"not a repository name: {repo!r} (write owner/name)")
        return rep.code()
    if moved_home_stop(host, rep):  # R398: before any read of the home folder and before any change
        return rep.code()
    if host.system() == "Windows":  # G8.59
        if limits:
            rep.stop(f"{WIN_NO_LIMIT.split('. ')[0]}, so --limits can hold nothing here. {nothing_changed()}. Your next step: run "
                     f"{C0}setup {repo}{C1} without it if that is well with you")
            return rep.code()
        if updates:  # R368: its writing is walked on Linux alone; said, never left out in silence
            rep.stop(f"--updates-on is not there on Windows yet. {nothing_changed()}. Your next step: the same command without it, "
                     "and the switch in Claude Code: type /plugin, open the Marketplaces tab, choose the catalog, choose \"Turn on auto-update\"")
            return rep.code()
        return setup_on_windows(repo, host, gh, rep, interactive, beside_live)
    entry = check_fresh_look(host, repo, rep)
    if entry is None:
        return rep.code()
    if not check_gh_road(host, rep, repo):  # R144: setup's own line names the account it acts as
        return rep.code()
    if not host.which("systemctl"):  # R271: only where this tool set something up before; elsewhere it stopped first
        rep.stop(f"systemctl could not be found with this PATH, and setup needs it. {nothing_changed()}. Your next step: "
                 "settle that first (a terminal whose PATH holds systemctl); then run the same command again")
        return rep.code()
    if systemd_runs_here(host) is False:  # R155: before the first write, on this computer and on GitHub
        rep.stop(no_systemd_words(nothing_changed(", on this computer or on GitHub") + "."))
        return rep.code()
    if not one_repository_here(host, repo, rep):
        return rep.code()
    survey_ = entry.get("survey") or {}
    if not check_beside_live(survey_, repo, beside_live, rep):
        return rep.code()
    lim = slice_limits(survey_, limits)
    floor = memory_floor_line(repo, lim)
    if floor:
        rep.stop(floor)
        return rep.code()
    rep.ok(setup_limits_words(lim, repo))  # R217: no command; the step's is the only one
    now_free = host.disk_free(host.home())  # read now, not the look's number
    if not check_disk_floor(now_free[0] if now_free else survey_.get("free"), rep, "no runner is set up"):
        return rep.code()
    if not check_persons_home(host, rep):
        return rep.code()
    why = watch_values_refused(host, path_for(resolve_programs(host, sorted(PROGRAMS))[0]))
    if why:  # R190: setup's own refusal, before its first write and before any admin step
        rep.stop(why)
        return rep.code()
    settle_begun_user(host, rep)  # R301: a user a cut setup made is this tool's, by its mark
    if lost_stop(host, rep, alone=True):  # R210: what carries this tool's names and its record does not name, before any change
        return rep.code()
    if not runner_user_is_ours_or_absent(host, rep):  # R129: before the person's lines and before any admin step
        return rep.code()
    if interactive is None:
        interactive = host.isatty()
    flags = (f" --limits {limits[0]},{limits[1]}" if limits else "") + (" --beside-live-too" if beside_live else "") \
        + (" --updates-on" if updates else "")
    if not persons_own_eyes(host, rep, setup_lines(repo, survey_, lim) + updates_ask(host, updates), interactive,
                            f"{C0}python3 -I {shell_word(tool_path())} setup {repo}{flags}{C1}"):
        return rep.code()
    if not ask_admin_once(host, rep, interactive):
        return rep.code()
    known = load_state(host)
    if ((known.get("runners") or {}).get(repo) or {}) and runner_gone(host):
        # R178: the runner user was removed outside this tool, its home with it (a home still there stopped setup
        # above, R173). Nothing of the old runner can be kept or registered again in place: what this tool recorded
        # of it is taken away first, read back (nothing is tried as that user), then setup starts fresh.
        rep.ok(f"the user {RUNNER_USER} was removed outside this tool, its home with it: what this tool recorded of "
               f"{repo}'s runner here is taken away first, read back, then setup starts fresh")
        if not remove_one(gh, host, repo, known, rep, DRAIN_WAIT_S, 10, f"setup {repo}"):
            return rep.code()
        known = load_state(host)
    if ((known.get("runners") or {}).get(repo) or {}).get("gone_on_github"):
        reregister(gh, host, repo, known, rep)  # G5.12
        return rep.code()
    adopt_unfinished(host, known, {repo})
    left = (known.get("runners") or {}).get(repo) or {}
    if left.get("unfinished") or left.get("removing"):
        # R71: run again after a cut, setup finishes it: what the cut setup made is taken away, read back, then fresh.
        rep.ok(f"a setup or removal of {repo} here was cut part-way: what it made is taken away first, read back, "
               "then setup starts fresh")
        if not remove_one(gh, host, repo, known, rep, DRAIN_WAIT_S, 10, f"setup {repo}"):
            return rep.code()
    if left.get("unit") and limits is not None:  # R92: an installed runner's limits change in place
        code = change_limits(host, repo, known, lim, rep)
        if code == EXIT_OK:
            updates_on(host, rep, updates)
        return rep.code()
    if left.get("unit"):  # G4.10 (R101): an installed runner: this version's copy for the watch, nothing else touched
        if install_watch(host, rep, repo=repo):
            kind, words = copy_version_line(host, repo)
            (rep.ok if kind == "ok" else rep.warn)(words + "; the runner, its service, its limits and a running job "
                                                   "were not touched")
            refresh_hooks(host, repo, runner_folder(repo), rep)
            if rep.code() == EXIT_OK:
                updates_on(host, rep, updates)
        return rep.code()
    folder = runner_folder(repo)
    labels = runner_labels(survey_)
    runner_name = f"minions-{re.sub(r'[^A-Za-z0-9-]', '-', host.hostname())}"[:60]
    known = load_state(host)
    if repo not in (known.get("runners") or {}):  # R71, R155: written before the first write, so a cut is found again
        known.setdefault("setting_up", {})[repo] = {"name": runner_name, "folder": folder, "labels": labels,
                                                    "time": host.now().strftime("%Y-%m-%dT%H:%M:%SZ")}
        save_state(host, known)
    if not setup_writes(gh, host, repo, folder, labels, runner_name, survey_, lim, rep):
        # R155 (the stop-line rule): a stop after the first write names what it left and the one next step
        if rep.stopped or rep.blocked:
            say_what_setup_left(gh, host, repo, rep)
        return rep.code()
    both_sides(gh, host, repo, runner_name, unit_of(host, repo), labels, rep)
    if not rep.stopped and not rep.blocked:
        updates_on(host, rep, updates)
    return rep.code()


def runner_folder(repo: str) -> str:
    """The one folder a repository's runner has (setup's own rule; every record carries it)."""
    owner, name_ = repo.split("/", 1)
    return f"/home/{RUNNER_USER}/runners/{owner}-{name_}"


def unit_of(host: Host, repo: str) -> str:
    return ((load_state(host).get("runners") or {}).get(repo) or {}).get("unit") or ""


def setup_writes(gh: GitHub, host: Host, repo: str, folder: str, labels: list[str], runner_name: str, survey_: dict,
                 lim: dict, rep: Report) -> bool:
    """setup's road from its first write (the runner user) to the watch; False at the first step that stopped."""
    if not ensure_runner_user(host, rep):
        return False
    rel = runner_release(gh, repo, host, rep)
    if rel is None:
        return False
    if not unpack_runner(host, rel, folder, rep, repo):
        return False
    if not register(gh, host, repo, folder, runner_name, labels, rep):
        return False
    if not lock_credentials(host, folder, rep):
        return False
    if not install_hooks(host, repo, folder, rep):
        return False
    version = runner_version(host, folder, rep) or rel["version"]
    unit = install_service(host, folder, unit_name(folder, runner_name), survey_, rep, lim)
    if unit is None:
        return False
    swap_kept = say_swap_cap(host, rep)  # R94: read from the running slice; only "kept" is recorded as kept
    data = load_state(host)
    if swap_kept:
        lim = {**lim, "swap_kept": True}
    data.setdefault("runners", {})[repo] = {"name": runner_name, "folder": folder, "unit": unit, "labels": labels,
                                            "version": version, "hooks": hook_dir(repo),
                                            "limits": {k: lim[k] for k in ("cores", "pct", "CPUQuota", "MemoryHigh",
                                                                           "MemoryMax", "MemorySwapMax",
                                                                           "swap_kept") if k in lim},
                                            "time": host.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                                            **{k: v for k, v in ((data.get("setting_up") or {}).get(repo) or {}).items()
                                               if k in ("env_sum", "env_aside", "hook_sums")}}  # R209, R360
    (data.get("setting_up") or {}).pop(repo, None)
    if "setting_up" in data and not data["setting_up"]:
        data.pop("setting_up")
    save_state(host, data)
    return install_watch(host, rep, repo=repo)


def what_setup_left(gh: GitHub, host: Host, repo: str) -> list[str]:
    """R155 (rule 11, rule 24): what a setup cut part-way left of itself, each part read now from the thing itself
    (the user, the folder, the units, GitHub's list), never from the record alone. A read that gave no answer is
    named as not read, never left out."""
    data = load_state(host)
    entry = (data.get("setting_up") or {}).get(repo) or (data.get("runners") or {}).get(repo) or {}
    items = []
    if runner_user_state(host)[0] != "absent":  # R172: there, or not read (named, never taken for gone)
        items.append(f"the user {RUNNER_USER} and its home")
    for what, path in (("the runner's folder", entry.get("folder")), ("the job hooks", hook_dir(repo))):
        there = root_test(host, path) if path else False
        if there is not False:
            items.append(f"{what} {path}" + ("" if there else
                                                    f" (not read: {test_why(path, CLOSED_HERE)}, so it is named, not "
                                                    "taken for gone)"))
    units = host.listdir_or_none("/etc/systemd/system")
    unit = entry.get("unit") or (unit_name(entry["folder"], entry["name"]) if entry.get("folder") and entry.get("name")
                                 else "")
    if units is None:
        items.append("the services: not read")
    else:
        items += [f"the service {u}" for u in (unit, f"{WATCH_UNIT}.timer") if u and u in units]
    if entry.get("name"):
        s, r = read_runner(gh, repo, entry["name"])
        if r is not None:
            items.append(f"on GitHub, the runner {entry['name']} registered to {repo} ({r.get('status') or 'status not read'})")
        elif s != 200:
            items.append(f"on GitHub, whether {entry['name']} is registered: not read ("
                         f"{answer_told(s, gh)})")  # R231
    if data.get("dependency_packages"):
        items.append("system packages the runner's own dependency script added ("
                     + ", ".join(data["dependency_packages"]) + "; these stay after uninstall too, as another program "
                     "may use them)")
    if begun_packages(data):  # R301
        items.append("system packages the runner's own dependency script may have added (a setup began it at "
                     f"{begun_packages(data)} and what it added was not read, so which is not known{packages_log(host)}; "
                     "they stay after uninstall too, as another program may use them)")
    if data.get("dependency_packages_changed"):  # R186
        items.append("system packages whose version changed while the runner's own dependency script ran ("
                     + versions_said(data["dependency_packages_changed"]) + "; these stay at those versions after "
                     "uninstall too, as another program may use them)")
    return items


def say_what_setup_left(gh: GitHub, host: Host, repo: str, rep: Report) -> None:
    """R155 (the stop-line rule, rule 11): setup's last line after a stop names what it left and the one next step."""
    items = what_setup_left(gh, host, repo)
    if not items:  # the record stays: a read can be wrong, and setup or uninstall finishes from it (R71)
        rep.stop(f"setup of {repo} stopped, and nothing of it was found made, on this computer or on GitHub (read "
                 f"now). Your next step: settle what the line above says, then run {C0}setup {repo}{C1} again")
        return
    rep.stop(f"setup of {repo} stopped part-way, and this is left of it: {'; '.join(items)}. Your next step: settle "
             f"what the line above says, then {C0}setup {repo}{C1} again finishes it; or {C0}uninstall {repo}{C1} takes it away, "
             "read back")


# ---------------------------------------------------------------------------------------------------- G4 keep ready

HOOKS_ROOT = "/usr/local/lib/windstorm-repo-minions"
DISK_FLOOR = 5 * 1024 ** 3  # G4.3: under this much free space for the work folders, the runner is to be held
JOB_HOURS_MOST = 6  # GitHub's default job time limit; a lock left by a runner that died ends by itself after this
HELD_LABEL = "minions-held"
RECORD_NAME = "repo-minions-record"  # G6.10: in the person's home, theirs
RECORD_README = ("What Windstorm Repo Minions did on this computer, kept for you by its uninstall.\n"
                 "journal.log: every step it took, written before the step ran.\n"
                 "jobs-*.log: each job's start and end on this computer (start or end, the time in seconds since 1970, "
                 "the run, its attempt, the memory limit's kill count, the job).\n"
                 "kept-env-*: there only if this tool kept a runner's settings file (.env) for you. It holds that "
                 "file's lines as they were, your own too, and such a line can be a key or a password. Read it before "
                 "you share this folder or put it in a backup.\n"
                 "No login or key of this tool's own is in here.\n"
                 "The folder is yours: keep it, or delete it whenever you like.\n")
RECORDS_ROOT = "/var/lib/windstorm-repo-minions"  # G5.7, G5.14: each job's start and end, as this computer saw them
# G5.15 (P1a): the watch writes, as you, the time it last READ the repository private; the job-start hook, as the
# runner user, refuses a job when that is older than SEEN_FRESH_S (after waiting HOLD_WAIT_S for a fresh one) or says
# "public". So a blind watch (no GitHub CLI, no login, no network, or not running) holds the runner on this computer,
# with no GitHub call and no admin rights.
SEEN_ROOT = f"{RECORDS_ROOT}/seen"
SEEN_PASSES = 3  # as for a silent watch (G5.3): one or two missed reads are a blip; three are 15 minutes blind
HOLD_WAIT_S = 360  # longer than one watch interval: after a boot or a wake the next pass comes within it
FIRST_PASS_S = 120  # the watch's first pass after a start of the computer (its timer's OnBootSec)
FIRST_PASS_GRACE_S = 90
FIRST_PASS_BY_S = FIRST_PASS_S + FIRST_PASS_GRACE_S  # by then it has run: the timer may be 30 s late, and the pass itself takes a while
# G8.9 (P1a run B): every program the tool runs by name, and why. setup resolves each to a full path with your PATH,
# and its services run with exactly those folders (a system service has the system's PATH, not yours: a `gh` in
# your own folder was not found, in silence). A test fails when the tool runs a program by name not listed here.
PROGRAMS = {
    "gh": "every GitHub call", "systemctl": "services and timers", "busctl": "what systemd parsed of a unit (R190)", "sudo": "admin steps, after one password",
    "systemd-detect-virt": "the disk kind", "pgrep": "runner processes", "kill": "a stop by exact PID",
    "useradd": "the runner's user", "userdel": "removing it", "install": "folders and the tool's copy",
    "tee": "writing root's files from standard input", "mv": "a new job hook over the old one, in one step (R306)", "cat": "reading root's files", "chown": "ownership",
    "chmod": "modes", "stat": "reading modes back", "id": "your group", "getent": "whether the runner user is there, by its exit code (R172)", "rm": "removing files", "test": "a path exists", "sh": "runs test -e with its answer marked (R167)",
    "bash": "the runner's own scripts", "env": "a step's own settings, such as: ask nothing (R302)",
    "systemd-inhibit": "the two locks during a job",
    "journalctl": "the runner's own log lines", "sha256sum": "the runner's checksum", "tar": "unpacking the runner",
    "mktemp": "a root-only folder for the download", "find": "emptying the runner's records, as the runner",
    "rmdir": "an emptied folder", "crontab": "the runner user's crontab off", "atq": "its at jobs, read",
    "atrm": "its at jobs off", "loginctl": "its linger off", "cp": "the runner's service script, as the runner",
    "dpkg-query": "the system's package list, read as you", "rpm": "the system's package list, read as you",
}
DARWIN_ONLY = {"launchctl", "pmset", "diskutil", "sw_vers", "sysctl", "netstat"}  # macOS; resolved there, later
# The programs the two job hooks run (as the runner user, which cannot enter your home folder).
WINDOWS_PROGRAMS = {  # each started by its whole path from Windows' own folders (G8.51)
    "powershell.exe": "every read of Windows, each folder's access list, and the watch's task", "sc.exe": "the runner's service",
    "powercfg.exe": "when this computer goes to sleep by itself",
    "whoami.exe": "your account's number and whether this terminal has administrator rights"}
HOOK_PROGRAMS = ("awk", "date", "cat", "dirname", "mkdir", "chmod", "env", "setsid", "systemd-inhibit", "sleep",
                 "pgrep", "seq", "kill", "rm", "find", "df", "tail", "head", "wc", "tr", "python3")
MEMORY_EVENTS = f"/sys/fs/cgroup/{SLICE}/memory.events"  # its oom_kill count: a kill by OUR memory limit
MEMORY_PRESSURE = f"/sys/fs/cgroup/{SLICE}/memory.pressure"  # R87: how much of the last minute jobs stalled on memory
MEMORY_CURRENT = f"/sys/fs/cgroup/{SLICE}/memory.current"
MEMORY_HIGH = f"/sys/fs/cgroup/{SLICE}/memory.high"
HELD_FULL_PCT = 10.0  # R87: every job task stalled on memory for at least this share of the last minute
HELD_PASSES = 2  # R87: named once this many watch passes in a row found the job held
DRAIN_WAIT_S = 1800
# G4.4 and G4.9: exactly two locks while a job runs, both nested in one process group the hooks start and end.
# `idle` in block mode stops only the computer's own idle sleep; `sleep` in DELAY mode only delays a sleep that was
# asked for (logind's InhibitDelayMaxSec), never refuses it. Never the lid, the keys, shutdown, or sleep in block mode.
INHIBIT_IDLE = ["systemd-inhibit", "--what=idle", "--mode=block", "--who=Windstorm Repo Minions",
                "--why=a job is running; this holds only the computer's own idle sleep"]
INHIBIT_SLEEP_DELAY = ["systemd-inhibit", "--what=sleep", "--mode=delay", "--who=Windstorm Repo Minions",
                       "--why=a job is running; a sleep you ask for still happens, a few seconds later"]
FORBIDDEN_INHIBIT = ("handle-lid-switch", "handle-suspend-key", "handle-hibernate-key", "handle-power-key",
                     "handle-reboot-key", "shutdown")


def inhibitor_argv() -> list[str]:
    """The one command the job-started hook runs to hold the two locks, ending by itself after JOB_HOURS_MOST."""
    return INHIBIT_IDLE + INHIBIT_SLEEP_DELAY + ["sleep", str(JOB_HOURS_MOST * 3600)]


def sh_quote(argv: list[str]) -> str:
    return " ".join("'" + a.replace("'", "'\\''") + "'" for a in argv)


def hook_dir(repo: str) -> str:
    owner, name = repo.split("/", 1)
    return f"{HOOKS_ROOT}/{owner}-{name}"


def records_dir_of(folder: str) -> str:
    return f"{RECORDS_ROOT}/{os.path.basename(folder.rstrip('/'))}"


def keep_jobs_record(host: Host, records: str, rep: Report) -> str | bool:
    """G6.10: before a runner's jobs' records are deleted, they are added to the person's record. "kept" when they
    were; "nothing" when there was no file of the hooks' to keep (no job ran, or a job put a link there); False when
    they could not be read or written: then they stay where they are (rule 6), and the removal goes on without them."""
    path = records.rstrip("/") + "/jobs.log"
    if records in rep.stayed.get("records", []):
        return False  # said once, at the first read of it in this run
    if runner_gone(host):  # R167 (FAULT 2): read from the user's own state; nothing is tried as a user that is gone
        rep.warn(f"the jobs' records in {records} are kept where they are, not deleted: the user {RUNNER_USER} is "
                 "gone, so nothing reads them as that user, and root never reads what a job could write (a job can "
                 "put a link there). They are yours to read or delete")
        rep.stayed.setdefault("records", []).append(records)
        rep.stayed["records_why"] = (f"the user {RUNNER_USER} is not on this computer, and root never reads what "
                                     "a job could write")  # change 2: what was read, never how it came about
        return False
    # R128 (rule 28): the runner user writes this folder, so a job can put a link where jobs.log was. It is read as
    # the runner user only (never as root, never as you), and only when it is a plain file: a link is not what the
    # hooks wrote, so it is named, never followed, and deleted with the folder (rule 23).
    # R172 (rule 30): whether it is there is the marked test's own answer, never stat's words.
    there = marked_answer(*as_runner(host, marked_test(path)))
    if there is False:
        return "nothing"  # no job ever ran: nothing to keep
    text, why = None, "whether it is there could not be read"
    if there:
        rc, kind = as_runner(host, ["stat", "-c", "%F", path])
        kind = kind.strip(BLANKS)
        if rc == 0 and kind not in ("regular file", "regular empty file"):
            rep.warn(f"{path} is a {kind}, not the file this tool's job hooks write: it is not followed or copied to "
                     "your record, and is deleted with its folder")
            return "nothing"
        if rc == 0:
            rc, out = as_runner(host, ["cat", path])
            text, why = (out, "") if rc == 0 else (None, code_words("cat", rc, out, tail(out)))
        else:
            why = code_words("stat", rc, kind, tail(kind))
    if text is None:  # rule 7: no "run it again" here, as nothing would read differently then
        rep.warn(f"the jobs' records in {records} could not be read ({why}), so they are kept where they are, not "
                 "deleted, and named in the census. They are yours to read or delete")
        rep.stayed.setdefault("records", []).append(records)
        rep.stayed["records_why"] = f"they could not be read ({why})"
        return False
    try:
        if text:
            host.keep_in_record(f"jobs-{os.path.basename(records.rstrip('/'))}.log", text if text.endswith("\n")
                                else text + "\n")
        host.keep_in_record("README.txt", RECORD_README, append=False)
    except OSError as e:
        rep.warn(f"the jobs' records in {records} could not be added to your record ({host.record_dir()}: "
                 f"{e.strerror or e}), so they are kept where they are, not deleted; free the space or the folder, "
                 "then run the same command again")
        return False
    return "kept"


def journal_kept_already(host: Host, text: str) -> int:
    """R212: how much of this journal already ends the person's record, in whole lines from its start: a run cut
    after the journal was added and before journal.log was deleted added it then, and this run's own steps come
    after it. 0 when the record holds no journal or it cannot be read: then the whole is added, nothing lost."""
    if "journal.log" not in (host.record_names() or []):
        return 0
    try:
        kept = host.read_private(os.path.join(host.record_dir(), "journal.log")).decode("utf-8", errors="replace")
    except OSError:
        return 0
    kept = kept.replace("\r\n", "\n").replace("\r", "\n")  # R328: line ends read as the journal's own text is (Windows writes CR LF)
    k = len(text)
    while k > 0:
        if kept.endswith(text[:k]):
            return k
        k = text.rfind("\n", 0, k - 1) + 1
    return 0


def keep_journal_record(host: Host, rep: Report) -> bool:
    """G6.10: the journal of every step goes to the person's record before the tool's state folder is deleted."""
    path = os.path.join(host.state_dir(), "journal.log")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except FileNotFoundError:
        return True
    except OSError as e:
        rep.warn(f"the journal ({path}) could not be read ({e.strerror or e}), so this tool's state folder is kept "
                 "where it is; the same command run again moves it to your record")
        return False
    try:
        host.keep_in_record("journal.log", text[journal_kept_already(host, text):])  # R212: once, after a cut too
        host.keep_in_record("README.txt", RECORD_README, append=False)
    except OSError as e:
        rep.warn(f"the journal could not be added to your record ({host.record_dir()}: {e.strerror or e}), so this "
                 "tool's state folder is kept where it is; free the space or the folder, then run the same command "
                 "again")
        return False
    return True


def kept_envs(host: Host) -> list[str]:
    """R209: the runner settings files kept in the person's record, by their exact name format."""
    return sorted(n for n in host.record_names() or [] if n.startswith(KEPT_ENV) and re.fullmatch(RECORD_NAMES, n))


def delete_record_if_typed(host: Host, rep: Report) -> None:
    """G6.10: the person's record is deleted only on `--delete-record`, confirmed by a word typed at a terminal."""
    d = host.record_dir()
    if host.record_count() == (0, 0):
        rep.ok(f"no record of yours to delete ({d} is not there)")
        return
    if host.record_count() is None:  # row R324: never asked to delete what could not be read
        rep.warn(f"your record ({d}) could not be read, so nothing of it was deleted and you were not asked; when it "
                 "reads again, run the same command again")
        return
    if not host.isatty():
        rep.need(f"deleting your record ({d}) is your own choice, typed at your own terminal: run the same command "
                 "there and type delete when it asks; until then it is kept", blocks=False)
        return
    kept = kept_envs(host)  # R209: the person's kept settings go with it, so they are named first
    held = (f" It holds {len(kept)} settings file{'s' if len(kept) != 1 else ''} of a runner's kept for you, which go "
            f"with it: {', '.join(kept)}." if kept else "")
    word = last_wait(f"Type delete to delete your record of what this tool did ({d}).{held} Or press Enter to keep "
                     "it: ", host.ask)  # R208 (k): after uninstall's last change to this tool's record, the lock let go
    if word.strip(BLANKS) != "delete":
        rep.ok(f"your record ({d}) is kept, as you chose")
        return
    left = host.delete_record() or []
    if host.record_count() == (0, 0):
        rep.ok(f"your record ({d}) is deleted, as you typed")
    elif left:
        theirs = [n for n in left if n != LEFT_BEHIND]
        if theirs:
            rep.stayed["record"] = theirs  # R136 (rule 8): the person's, named in the census with why
        kept = [f"left in {d}: {LIST_IS}"] if theirs != left else []  # R310
        kept += [f"left in {d}, not written by this tool: {', '.join(theirs)}"] if theirs else []
        rep.ok("your record's files are deleted, as you typed; " + "; ".join(kept))
    else:
        rep.warn(f"your record ({d}) could not be deleted whole; it is yours to delete by hand")


def record_line(kind: str, records: str) -> str:
    """G5.7, G5.14: one line per job start or end: the time, the run, its attempt, the slice's kill count, the job."""
    return (f'REC={sh_quote([records + "/jobs.log"])}\n'
            f'oom="$(awk \'/^oom_kill /{{print $2}}\' {sh_quote([MEMORY_EVENTS])} 2>/dev/null)" || oom=\n'
            f'if [ -w "$(dirname "$REC")" ]; then {{ printf \'{kind} %s %s %s %s %s\\n\' "$(date -u +%s)" '
            '"${GITHUB_RUN_ID:-?}" "${GITHUB_RUN_ATTEMPT:-?}" "${oom:-?}" "${GITHUB_JOB:-?}" >> "$REC"; } 2>/dev/null || '
            'echo "minions: could not write this job\'s line in the record ($REC)"; fi\n')


# G5.15: read in the job-start hook. "public", "private", or "none" when the event's record names no repository.
EVENT_PY = ('import json,os\n'
            'try: r = json.load(open(os.environ["GITHUB_EVENT_PATH"],"rb")).get("repository") or dict()\n'
            'except Exception: r = dict()\n'
            'print("public" if r.get("private") is False or r.get("visibility") == "public" else '
            '"private" if r.get("private") is True else "none")')


def seen_path(folder: str) -> str:
    return f"{SEEN_ROOT}/{os.path.basename(folder.rstrip('/'))}"


def path_line(path: str | None) -> str:
    return f"export PATH={sh_quote([path])}\n" if path else ""


def job_started_script(folder: str, records: str | None = None, path: str | None = None, seen: str | None = None,
                       every_s: int = 300, hold_wait_s: int = HOLD_WAIT_S) -> str:
    """G4.4, G5.15: written by setup, owned by root, read-only to the runner user; runs as the runner user at each
    job's start, before any step of the job."""
    fresh_s = SEEN_PASSES * every_s
    recs = records or records_dir_of(folder)
    return f"""#!/bin/bash
# Windstorm Repo Minions, job started (G4.4, G4.9, G5.7, G5.15). Written by setup; owned by root.
# It refuses the job unless the watch read this repository private in the last {fresh_s // 60} minutes. A job that
# already ran here can have switched this hook off; the watch is the gate. Then it holds
# the computer's own idle sleep off and delays (never refuses) a sleep you ask for, while this job runs.
{path_line(path)}FOLDER={sh_quote([folder])}
STATE="$FOLDER/_minions"
SEEN={sh_quote([seen or seen_path(folder)])}
own_folder() {{
  if ! mkdir -p -- "$STATE" 2>/dev/null; then echo "minions: could not make this hook's own folder ($STATE). What it keeps there is not written"
  elif ! chmod 700 -- "$STATE" 2>/dev/null; then echo "minions: could not close this hook's own folder ($STATE) to other users. It may be readable by others"; fi
}}
own_folder
{record_line("start", recs)}seen_ok() {{
  v="$(cat "$SEEN" 2>/dev/null)"
  case "$v" in ''|*[!0-9]*) return 1 ;; esac
  now="$(date +%s)"
  [ "$v" -le $(( now + 60 )) ] && [ $(( now - v )) -le {fresh_s} ]  # a time in the future is not fresh
}}
# GitHub's own record of the event that started this job names the repository and whether it is private (push,
# pull_request and workflow_dispatch seen; a schedule's record has no repository). When the record cannot be read or
# names no repository, the watch's record alone decides: that is neither a refusal nor a pass by itself.
event="$(python3 -I -c '{EVENT_PY}' 2>/dev/null)" || event=
if [ "$event" = public ]; then
{record_line("refused-public", recs)}  echo "::error::Windstorm Repo Minions refused this job before any of its steps: GitHub's own record of this event says the repository is not private. On that computer, status says what to do."
  exit 1
fi
if [ "$(cat "$SEEN" 2>/dev/null)" != public ] && ! seen_ok; then
  echo "minions: the watch has not read this repository private in the last {fresh_s // 60} minutes; waiting up to {hold_wait_s // 60} minutes for it to"
  for _ in $(seq {hold_wait_s // 10}); do sleep 10; seen_ok && break; [ "$(cat "$SEEN" 2>/dev/null)" = public ] && break; done
fi
if [ "$(cat "$SEEN" 2>/dev/null)" = public ]; then
{record_line("refused-public", recs)}  echo "::error::Windstorm Repo Minions refused this job before any of its steps: the repository is no longer private. On that computer, status says what to do."
  exit 1
fi
if ! seen_ok; then
{record_line("refused-stale", recs)}  echo "::error::Windstorm Repo Minions refused this job before any of its steps: the watch on that computer has not read the repository private in the last {fresh_s // 60} minutes, so it may not be private now. On that computer, status says why and what to do."
  exit 1
fi
# R89: a hold left by an earlier job whose end hook never ran (its service stopped mid-job) ends here first.
# Three answers: no file (no hold), read (ended here), or there and unread (said, and left as it is).
if [ -f "$STATE/inhibit.pid" ]; then
  if old="$(cat "$STATE/inhibit.pid" 2>/dev/null)"; then
    case "$old" in ''|*[!0-9]*) ;; *) kill -TERM -- "-$old" 2>/dev/null || kill -TERM "$old" 2>/dev/null || : ;; esac
    rm -f -- "$STATE/inhibit.pid" 2>/dev/null || echo "minions: the file of the hold an earlier job left could not be deleted ($STATE/inhibit.pid). It stays"
  elif [ -e "$STATE/inhibit.pid" ]; then
    echo "minions: the hold left by an earlier job could not be read ($STATE/inhibit.pid); it was not ended"
  fi
fi
if command -v systemd-inhibit >/dev/null 2>&1; then
  env -u RUNNER_TRACKING_ID setsid {sh_quote(inhibitor_argv())} </dev/null >/dev/null 2>&1 &
  pid="$!"
  wrote='yes'; {{ echo "$pid" > "$STATE/inhibit.pid"; }} 2>/dev/null || wrote=no
  # Each systemd-inhibit takes its lock before it starts what it runs: once the last one's sleep runs, both
  # locks are held. Wait for that (5 s at most), so the job's first step already runs under them.
  for _ in $(seq 50); do pgrep -g "$pid" -x sleep >/dev/null 2>&1 && break; sleep 0.1; done
  if [ "$wrote" = no ]; then  # nothing could end a hold whose file is not there: it ends now
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || :
    echo "minions: could not write the hold's file ($STATE/inhibit.pid); the hold was ended now so it is not left on, and this computer may fall asleep by itself during this job"
  elif pgrep -g "$pid" -x sleep >/dev/null 2>&1; then
    echo "minions: this computer will not fall asleep by itself during this job (a sleep you ask for still happens)"
  else
    echo "minions: the locks against sleep were not seen taken; this computer may fall asleep by itself during this job"
  fi
else
  echo "minions: systemd-inhibit is missing, so this computer may fall asleep by itself during this job"
fi
exit 0
"""


# R305 (G5.35): the job-start hook's form on Windows. GitHub's runner starts it as `pwsh` or `powershell -command ". 'PATH'"`
# (read in its source, v2.339.0) and takes exit 0 as leave to run the job. In PowerShell a command that fails lets the
# script go on, and a script that comes to its end ends 0; so this one says yes in one place only, and no everywhere else.
# One pair of braces holds the whole of it: a file cut short does not parse, and that ends 1. It starts no program.
JOB_STARTED_PS1 = r"""if ($true) {
# Windstorm Repo Minions, job started (G5.15, G5.35). Written by setup; only administrators may change it.
# It refuses the job unless the watch read this repository private in the last @MINUTES@ minutes. A job that
# already ran here can have switched this hook off; the watch is the gate.
$ErrorActionPreference = 'Stop'
$let = $false
$kind = 'stale'
$why = 'this computer''s guard did not come to its end'
$records = @RECORDS@
function Say([string]$line) { [Console]::Out.WriteLine($line) }
function Note([string]$what) {
  try {
    $run = $env:GITHUB_RUN_ID; if (-not $run) { $run = '?' }
    $try = $env:GITHUB_RUN_ATTEMPT; if (-not $try) { $try = '?' }
    $job = $env:GITHUB_JOB; if (-not $job) { $job = '?' }
    $at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    [IO.File]::AppendAllText((Join-Path $records 'jobs.log'), "$what $at $run $try ? $job`n", (New-Object Text.UTF8Encoding $false))
  } catch { Say ('minions: this job could not be written down on this computer: ' + $_.Exception.Message) }
}
function Seen {
  # what the watch last wrote: 'public', its time, or '' when it is not there or could not be read; $script:unread says why
  $script:unread = ''
  try {
    $f = New-Object IO.FileStream(@SEEN@, [IO.FileMode]::Open, [IO.FileAccess]::Read, ([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
    try { $text = (New-Object IO.StreamReader($f)).ReadToEnd() } finally { $f.Dispose() }
    return $text.Trim()
  } catch { $script:unread = $_.Exception.GetBaseException().Message; return '' }
}
function Fresh([string]$v) {
  if ($v -notmatch '\A[0-9]{1,12}\z') { return $false }
  $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  return (([long]$v -le ($now + 60)) -and (($now - [long]$v) -le @FRESH@))  # a time in the future is not fresh
}
function Event {
  # GitHub's own record of the event that started this job: 'public', 'private', or 'none' when it cannot be read or names
  # no repository: then the watch's record alone decides.
  try {
    $r = ([IO.File]::ReadAllText($env:GITHUB_EVENT_PATH) | ConvertFrom-Json).repository
    if (($r.private -is [bool] -and -not $r.private) -or ($r.visibility -eq 'public')) { return 'public' }
    if ($r.private -is [bool] -and $r.private) { return 'private' }
  } catch { }
  return 'none'
}
Note 'start'
try {
  $event_says = Event
  $v = Seen
  if ($event_says -ne 'public' -and $v -ne 'public' -and -not (Fresh $v)) {
    Say 'minions: the watch has not read this repository private in the last @MINUTES@ minutes; waiting up to @WAITMIN@ minutes for it to'
    $until = [DateTime]::UtcNow.AddSeconds(@WAIT@)
    while ([DateTime]::UtcNow -lt $until) { Start-Sleep -Seconds @STEP@; $v = Seen; if ($v -eq 'public' -or (Fresh $v)) { break } }
  }
  if ($event_says -eq 'public') {
    $kind = 'public'; $why = 'GitHub''s own record of this event says the repository is not private'
  } elseif ($v -eq 'public') {
    $kind = 'public'; $why = 'the repository is no longer private'
  } elseif (-not (Fresh $v)) {
    $why = 'the watch on that computer has not read the repository private in the last @MINUTES@ minutes, so it may not be private now'
    if ($script:unread) { $why = "what the watch on that computer last read could not be read ($($script:unread)), so the repository may not be private now" }
  } else {
    $let = $true
  }
} catch {
  $let = $false
  $why = "this computer's guard failed ($($_.Exception.GetBaseException().Message)), so whether the repository is private was not read"
}
if ($let -eq $true) {
  Say 'minions: this version does not hold off sleep: a job is lost when this computer goes to sleep'
  exit 0
}
Note "refused-$kind"
Say ("::error::Windstorm Repo Minions refused this job before any of its steps: $why. On that computer, status says why and what to do." -replace "[`r`n]+", ' ')
exit 1
}
"""


# R308 (G5.36): the job-completed hook's form on Windows. It ends 0 whatever it meets, so a job's own result is not changed
# by it, and says that a folder was emptied only after it read the folder empty, twice, a second apart. The delete is
# Windows' own `rd /s /q` on a whole folder, found in the system's folder and not by a path a job can set: it takes long
# paths and files marked read-only, and a link goes as a link. No name that a job chose stands on its command line.
JOB_COMPLETED_PS1 = r"""try {
# Windstorm Repo Minions, job completed (G4.3, G4.4, G5.36). Written by setup; only administrators may change it.
$ErrorActionPreference = 'Stop'
$folder = @FOLDER@
$records = @RECORDS@
function Say([string]$line) { [Console]::Out.WriteLine(($line -replace "[`r`n]+", ' ')) }
try {
  $run = $env:GITHUB_RUN_ID; if (-not $run) { $run = '?' }
  $try = $env:GITHUB_RUN_ATTEMPT; if (-not $try) { $try = '?' }
  $job = $env:GITHUB_JOB; if (-not $job) { $job = '?' }
  $at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  [IO.File]::AppendAllText((Join-Path $records 'jobs.log'), "end $at $run $try ? $job`n", (New-Object Text.UTF8Encoding $false))
} catch { Say ('minions: the end of this job could not be written down on this computer: ' + $_.Exception.Message) }
function Is-Link([string]$path) { return [bool]([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) }
function Real([string]$path) {
  # the folder by its whole path, only when it is inside this runner's _work and no part of it below the runner is a link
  if (-not $path) { return '' }
  $top = [IO.Path]::GetFullPath($folder).TrimEnd('\')
  $full = [IO.Path]::GetFullPath($path).TrimEnd('\')
  if (-not $full.StartsWith("$top\_work\", [StringComparison]::OrdinalIgnoreCase)) { return '' }
  $part = $top
  foreach ($name in $full.Substring($top.Length + 1).Split('\')) {
    if ($name -notmatch '\A[A-Za-z0-9._-]+\z') { return '' }
    $part = "$part\$name"
    if (Is-Link $part) { return '' }
  }
  return $full
}
function Left([string]$path) {
  # how many files and folders are in it, counted to @LEFT@ and no further; a link is counted and not entered.
  # $script:unread says why when a part of it could not be read.
  $script:unread = ''
  $count = 0
  $todo = New-Object 'Collections.Generic.Stack[string]'
  $todo.Push($path)
  while ($todo.Count) {
    $here = $todo.Pop()
    try {
      foreach ($one in [IO.Directory]::EnumerateFileSystemEntries($here)) {
        $count++
        if ($count -ge @LEFT@) { return $count }
        $kind = [IO.File]::GetAttributes($one)
        if (($kind -band [IO.FileAttributes]::Directory) -and -not ($kind -band [IO.FileAttributes]::ReparsePoint)) { $todo.Push($one) }
      }
    } catch { $script:unread = $_.Exception.GetBaseException().Message }
  }
  return $count
}
function Gone([string]$path) { $script:left = Left $path; return (($script:left -eq 0) -and -not $script:unread) }
function Links([string]$path) {
  # every folder in it that is another name for a place elsewhere, none of them entered. $script:holds names the first that is
  # not read as a plain link: a disk mounted in a folder (Windows says its volume, no path), or one nobody could tell from it.
  # $script:unread says why when a part of it could not be read: then nothing is known of what is mounted there
  $script:holds = ''
  $script:unread = ''
  $links = New-Object 'Collections.Generic.List[string]'
  $todo = New-Object 'Collections.Generic.Stack[string]'
  $todo.Push("\\?\$path")
  while ($todo.Count -and -not $script:holds -and -not $script:unread) {
    $here = $todo.Pop()
    try {
      foreach ($one in (New-Object IO.DirectoryInfo $here).EnumerateDirectories()) {
        $full = "$here\$($one.Name)"
        if (-not ($one.Attributes -band [IO.FileAttributes]::ReparsePoint)) { $todo.Push($full); continue }
        $to = [string]@($one.Target)[0]
        if ($one.LinkType -eq 'SymbolicLink' -or ($one.LinkType -eq 'Junction' -and $to -match '\A[A-Za-z]:\\')) { $links.Add($full); continue }
        $script:holds = $full.Substring(4)
        break
      }
    } catch { $script:unread = $_.Exception.GetBaseException().Message }
  }
  return , $links
}
function Unlink([string]$path) {
  # the look, and then each plain link away as the name it is, by the call Windows documents for that: rd meets none. A folder
  # that a program of the job still changes can fail either: three times, a second apart. $script:stuck: a link that did not go
  foreach ($time in 1, 2, 3) {
    if ($time -gt 1) { Start-Sleep -Seconds 1 }
    $script:stuck = ''
    $links = Links $path
    if ($script:holds) { return }
    if ($script:unread) { continue }
    foreach ($one in $links) {
      try {
        if ([IO.File]::GetAttributes($one) -band [IO.FileAttributes]::ReadOnly) { [IO.File]::SetAttributes($one, [IO.FileAttributes]::Normal) }
        [IO.Directory]::Delete($one)
      } catch { $script:stuck = "$($one.Substring(4)): $($_.Exception.GetBaseException().Message)" }
    }
    if (-not $script:stuck) { return }
  }
}
function Empty([string]$path) {
  # a program that holds a file for a moment, as a virus scanner does, is waited for: three times, a second apart
  foreach ($time in 1, 2, 3) {
    # set for this run, and cmd.exe gets it from here: the list of $start cannot be read where one name stands in it twice
    $env:MINIONS_EMPTY = "\\?\$path"
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = [Environment]::GetFolderPath('System') + '\cmd.exe'
    $start.Arguments = '/d /v:on /c rd /s /q "!MINIONS_EMPTY!"'
    $start.WorkingDirectory = $folder
    $start.UseShellExecute = $false
    $start.RedirectStandardError = $true  # one line for each file that stays: the count below says it in one
    $p = [Diagnostics.Process]::Start($start)
    $null = $p.StandardError.ReadToEnd()
    $p.WaitForExit()
    if (-not [IO.Directory]::Exists($path)) { $null = [IO.Directory]::CreateDirectory($path) }
    if (Gone $path) { return }
    Start-Sleep -Seconds 1
  }
}
$did = @()
foreach ($what in @($env:GITHUB_WORKSPACE, 'this job''s work folder', 'this job''s work folder was emptied'),
                  @("$folder\_work\_temp", 'this job''s temporary folder', ''),
                  @("$folder\_work\_actions", 'the folder of the actions this job fetched', 'the actions this job fetched were deleted')) {
  $given, $name, $words = $what
  try {
    if (-not $given) { continue }
    try { $dir = Real $given } catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { continue }  # none there
    if (-not $dir) {
      Say "minions: NOT emptied: $name, ${given}: it is a link or a mounted disk, or not inside this runner's own work folder, so nothing in it was touched"
      continue
    }
    if ($name -like '*actions*' -and (Gone $dir)) { continue }
    Unlink $dir
    if ($script:holds) {
      # the line is there to be pasted as an administrator, and a job chose the folder's name: a name with other letters gets no
      # line, nor one with a dot or a space at its end, which Windows drops from a line and so means the folder beside it
      $line = "with Windows' own mountvol and /D"
      if ($script:holds -cmatch '\A[A-Za-z]:(\\[A-Za-z0-9 ._-]*[A-Za-z0-9_-])+\z') { $line = "with this line: mountvol `"$($script:holds)`" /D" }
      Say "minions: NOT emptied: $name, ${dir}: another disk or folder is mounted there ($($script:holds)), or it could not be told from one, so no file in it was touched (links in it may be gone). On that computer, open a terminal with Run as administrator and take the mount away $line . What is on that disk stays; the end of the next job looks again, and empties the folder if nothing like that is left in it"
      continue
    }
    if ($script:unread) {
      Say "minions: NOT emptied: $name, ${dir}: whether a disk or a folder is mounted there could not be read ($($script:unread)), so no file in it was touched (links in it may be gone). The end of the next job tries again. If this line comes back, restart that computer; if it still does, look into that folder there before you delete it"
      continue
    }
    if ($script:stuck) {
      Say "minions: NOT emptied: $name, ${dir}: a link in it could not be taken away ($($script:stuck)), so no file in it was touched (other links in it may be gone). A program that still runs may hold it. On that computer, delete it when that program has ended, or after a restart"
      continue
    }
    Empty $dir
    $did += , @($dir, $name, $words)
  } catch { Say "minions: NOT emptied: $name, ${given}: $($_.Exception.GetBaseException().Message)" }
}
if ($did.Count) { Start-Sleep -Seconds 1 }  # read once more a moment later: a program of this job may still write there
foreach ($what in $did) {
  $dir, $name, $words = $what
  if (Gone $dir) { if ($words) { Say "minions: $words" }; continue }
  $n = "at least $($script:left) files and folders are still there after this job"
  if ($script:left -eq 0) { $n = "what is still there after this job could not be read ($($script:unread))" }
  Say "minions: NOT emptied: $name, ${dir}: $n. A program that still runs may hold them open or write there; the next job can meet what is left. On that computer, delete it when that program has ended, or after a restart"
}
$free = (New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($folder))).AvailableFreeSpace
if ($free -lt @FLOOR@) { Say 'minions: less than @FLOORGB@ GB free for the work folders: run drain before the disk fills' }
} catch { [Console]::Out.WriteLine('minions: what this computer does after a job did not come to its end: ' + $_.Exception.GetBaseException().Message) }
exit 0
"""


def ps_quote(text: str) -> str:
    """One literal text in PowerShell: in single quotes, where nothing is replaced; PowerShell takes the four curly single
    quotes for the straight one, so each of the five is doubled."""
    return "'" + re.sub("(['‘’‚‛])", r"\1\1", text) + "'"


def job_started_ps1(records: str, seen: str, every_s: int = 300, hold_wait_s: int = HOLD_WAIT_S) -> bytes:
    """G5.35: the job-start hook for Windows, as the bytes of its file: UTF-8 with a mark at its start, without which
    Windows' own PowerShell 5.1 reads a folder's name in the computer's code page."""
    fresh_s = SEEN_PASSES * every_s
    fill = {"RECORDS": ps_quote(records), "SEEN": ps_quote(seen), "FRESH": str(fresh_s), "MINUTES": str(fresh_s // 60),
            "WAIT": str(hold_wait_s), "WAITMIN": str(hold_wait_s // 60), "STEP": str(max(1, min(10, hold_wait_s // 2)))}
    return ps1_file(JOB_STARTED_PS1, fill)


def job_completed_ps1(folder: str, records: str) -> bytes:
    """G5.36: the job-completed hook for Windows, as the bytes of its file."""
    return ps1_file(JOB_COMPLETED_PS1, {"FOLDER": ps_quote(folder), "RECORDS": ps_quote(records), "LEFT": str(LEFT_COUNT),
                                        "FLOOR": str(DISK_FLOOR), "FLOORGB": str(DISK_FLOOR // 1024 ** 3)})


def ps1_file(text: str, fill: dict[str, str]) -> bytes:
    return b"\xef\xbb\xbf" + re.sub(r"@([A-Z]+)@", lambda m: fill[m[1]], text).replace("\n", "\r\n").encode("utf-8")


def named_answers(out: str) -> dict[str, str]:
    """The NAME=VALUE lines of a PowerShell question. Windows ends each line with a carriage return too (seen 2026-12-13 on a
    laptop: without this, "tasks=0" was no answer)."""
    return dict(x.rstrip("\r").split("=", 1) for x in lines_of(out) if "=" in x)


def powershell_why(rc: int, out: str) -> str:
    """Why a PowerShell question or step failed, in its own words: the message, which it prints first and can break over some
    lines, not the place in the script that follows it. Its last line is no reason: it is empty (seen 2026-12-13 on a laptop:
    a refused task was said with no reason) or an error's number."""
    say = []
    for x in lines_of(said(out)):
        x = re.sub(r"\x1b\[[0-9;]*m", "", x).strip(BLANKS + "\r")
        if x.startswith("+ ") or re.search(r":[0-9]+ \S+:[0-9]+$", x) or x == "Line |":
            break
        say += [x] if x else []
    return code_words("PowerShell", rc, out, " ".join(say)[:240])


# The five places PowerShell reads its script setting from, the strongest first, and what each word lets this tool's own
# files do (about_Execution_Policies). Process is this run's own and says nothing about the computer.
PS_SCOPES = ("MachinePolicy", "UserPolicy", "Process", "CurrentUser", "LocalMachine")
PS_RUNS, PS_BLOCKS = ("RemoteSigned", "Unrestricted", "Bypass"), ("AllSigned", "Restricted")
PS_LIST = "Get-ExecutionPolicy -List | ForEach-Object { '{0}={1}' -f $_.Scope, $_.ExecutionPolicy }"
PS_SETTING = ("PSExecutionPolicyPreference", "RemoteSigned")  # for the runner's own programs, in its own settings file


def script_setting(host: Host, program: str) -> tuple[str, str]:
    """G8.45: may PowerShell run the runner's script files here? `program` is the PowerShell GitHub's runner starts. Answers
    ("runs", ""), ("default", "") where nothing is set, so setup gives the runner's programs PS_SETTING, ("blocked", who set
    it) or ("unread", why). What an organisation set stands above PS_SETTING, and what the person set is theirs."""
    rc, out = host.run([program, "-NoProfile", "-NonInteractive", "-Command", PS_LIST])
    got = named_answers(out)
    if rc != 0 or any(got.get(s) not in (*PS_RUNS, *PS_BLOCKS, "Undefined") for s in PS_SCOPES):
        return "unread", powershell_why(rc, out)
    for scope in PS_SCOPES:
        if scope != "Process" and got[scope] != "Undefined":
            who = {"MachinePolicy": "an organisation's policy for this computer", "UserPolicy": "an organisation's policy for "
                   "your account", "CurrentUser": "a setting of your account"}.get(scope, "a setting of this computer")
            return ("runs", "") if got[scope] in PS_RUNS else ("blocked", f"{who} ({scope}: {got[scope]})")
    return "default", ""


# The runner's folder on Windows: who may do what in it, by account number, so no language of Windows changes the read.
# SYSTEM and administrators everything, the runner's account everything but giving rights away; nobody else, nothing inherited.
SID_SYSTEM, SID_ADMINS = "S-1-5-18", "S-1-5-32-544"
SDDL_NAMES = {"SY": SID_SYSTEM, "BA": SID_ADMINS, "BU": "S-1-5-32-545", "NS": "S-1-5-20", "LS": "S-1-5-19"}
SID_USERS = "S-1-5-32-545"  # every account of this computer
RIGHTS_ALL, RIGHTS_CHANGE, RIGHTS_READ = "FA", "0x1301bf", "0x1200a9"
CHANGE, READ = ("M", RIGHTS_CHANGE), ("RX", RIGHTS_READ)  # as icacls is given them, and as they read back


def folder_access_wanted(may: dict) -> set[tuple[str, str]]:
    return {(RIGHTS_ALL, SID_SYSTEM), (RIGHTS_ALL, SID_ADMINS)}.union((how[1], sid) for sid, how in may.items())


def read_access(text: str) -> tuple[str, bool, list[tuple[str, str, str, str]]] | None:
    """Windows' own one-line form of a folder's access (SDDL): its owner, whether it is cut off from the folders above, and
    each entry as (kind, flags, rights, account number). None where it is not that form whole."""
    m = re.fullmatch(r"O:(.+?)G:(.+?)D:([A-Z]*)((?:\([^()]*\))*)", text)
    parts = [x.split(";") for x in re.findall(r"\(([^()]*)\)", m[4])] if m else []
    if not m or any(len(x) != 6 or x[3] or x[4] for x in parts):
        return None
    return SDDL_NAMES.get(m[1], m[1]), "P" in m[3], [(x[0], x[1], x[2], SDDL_NAMES.get(x[5], x[5])) for x in parts]


def there_or_why(path: str, follow: bool = False) -> tuple[bool | None, str]:
    """Row R325: whether a name is there, read by the name itself, a link not followed: (True, ""); (False, "") where it is
    not there; (None, what the system said) where it could not be read. Python's lexists answers False for both of the last
    two, and Windows 11 (seen 2026-12-15) refuses a read through a link an ordinary account made with an error that is not
    "not found". With `follow`, read as os.path.exists reads it, through a link (row R324)."""
    try:
        (os.stat if follow else os.lstat)(path)
        return True, ""
    except (FileNotFoundError, NotADirectoryError):
        return False, ""
    except OSError as e:
        return None, e.strerror or str(e)


def itself_or_why(folder: str) -> tuple[bool, str]:
    """G8.46: whether a folder on Windows is where its name says, and not a link to another place: (True, ""), a link
    (False, ""), or one that could not be read (False, what the system said). Windows 11 (build 26300, seen 2026-12-13
    and 2026-12-15) will not let this run follow a link an ordinary account made ("contains an untrusted mount point"),
    and that answer comes for a plain folder below such a link too: never "a link" for what was not read (row R324);
    never itself either, so each caller's stop stays."""
    try:
        return os.path.realpath(folder) == os.path.join(os.path.realpath(os.path.dirname(folder)), os.path.basename(folder)), ""
    except OSError as e:
        return False, e.strerror or str(e)


def access_now(host: Host, folder: str, may: dict, shell: str = "powershell.exe") -> tuple[str, str]:
    """Who may open one of setup's folders, read now: ("as set", ""); ("not ours alone", what was read); ("unread", why)."""
    rc, out = host.run([shell, "-NoProfile", "-NonInteractive", "-Command", f"(Get-Acl -LiteralPath {ps_quote(folder)}).Sddl"])
    itself, unread = itself_or_why(folder)
    if unread:
        return "unread", f"{folder} could not be read ({unread})"
    if not itself:
        return "not ours alone", f"{folder} is a link to another place"
    got = read_access(str(out).rstrip("\r\n")) if rc == 0 else None
    if got is None:
        return "unread", f"who may open {folder} could not be read ({powershell_why(rc, out)})"
    owner, cut, rules = got
    if owner != SID_ADMINS or not cut or len(rules) != len(may) + 2 or {r[2:] for r in rules} != folder_access_wanted(may) \
            or any(r[:2] != ("A", "OICI") for r in rules):
        return "not ours alone", (f"{folder} does not read as set: its owner is {owner}, it "
                                  + ("is cut off from" if cut else "takes rights of") + " the folders above, and its list is "
                                  + (", ".join("/".join(r) for r in rules) or "empty"))
    return "as set", ""


def own_folder(host: Host, folder: str, may: dict, shell: str = "powershell.exe") -> tuple[str, str]:
    """G8.46: makes one of setup's folders on Windows, gives it its own access list and reads that back, before anything is put
    in it. `may`: who beside SYSTEM and administrators, by account number: CHANGE for the runner's service in the runner's own
    folder. ("made", ""), or a stop, with nothing in it: ("there", why) something of that name is there and is never taken
    over; ("not ours alone", what was read); ("unread", why)."""
    try:
        os.mkdir(folder)
    except FileExistsError:
        return "there", f"{folder} is there already, and this tool's record does not name it, so it was not touched"
    except OSError as e:
        return "unread", f"{folder} could not be made ({e.strerror or e})"
    # R327: written whole by account number, as Windows keeps it (SDDL): owner, cut off from the folders above, each entry; no
    # number is looked up by name, so the runner service's own account, there only once its service is made, is named before.
    # Its group is left as Windows gave it (seen 2026-12-16: the same as icacls left it).
    sddl = "O:BAD:PAI" + "".join(f"(A;OICI;{how};;;{sid})" for sid, how in ((SID_SYSTEM, RIGHTS_ALL), (SID_ADMINS, RIGHTS_ALL),
                                                                          *((x, y[1]) for x, y in may.items())))
    rc, out = host.run([shell, "-NoProfile", "-NonInteractive", "-Command",
                        f"$ErrorActionPreference = 'Stop'; $a = Get-Acl -LiteralPath {ps_quote(folder)}; "
                        f"$a.SetSecurityDescriptorSddlForm({ps_quote(sddl)}, 'Owner, Access'); Set-Acl -LiteralPath {ps_quote(folder)} -AclObject $a"])
    if rc != 0:
        return "unread", f"the access list of {folder} could not be set ({powershell_why(rc, out)})"
    kind, why = access_now(host, folder, may, shell)
    if kind != "as set":
        return kind, why
    inside = host.listdir_or_none(folder)
    if inside is None:
        return "unread", f"what is in {folder} could not be read back"
    if inside:
        return "not ours alone", f"{len(inside)} thing(s) came into {folder} while it was made"
    return "made", ""


def unpack_zip(archive: str, folder: str) -> str:
    """G8.50: the runner's archive for Windows, its checksum read before, into the folder own_folder has just made, so each
    file takes that folder's access list. "" or why not. Every name is read before anything is written: one that leaves the
    folder, names a drive or a stream, is a link or comes twice, and nothing is unpacked. Then each file is read back by its size."""
    import zipfile
    import zlib
    try:
        with zipfile.ZipFile(archive) as z:
            all_ = z.infolist()
            odd = [x.filename for x in all_ if x.filename.startswith("/") or re.search(r'[\\:*?"<>|\x00-\x1f]', x.orig_filename)
                   or any(part in ("", ".", "..") or part != part.rstrip(". ") for part in x.filename.rstrip("/").split("/"))
                   or stat.S_ISLNK(x.external_attr >> 16)]
            if odd or len({x.filename.lower() for x in all_}) != len(all_) or not any(not x.is_dir() for x in all_):
                return (f"the runner's archive holds a name this tool does not unpack ({plain(odd[0])[0][:120]})" if odd else
                        "the runner's archive is empty, or holds one name twice") + ": nothing was unpacked"
            if os.listdir(folder):
                return f"{folder} is not empty: nothing was unpacked"
            z.extractall(folder)  # it checks each file's own sum as it writes it
            short = [x.filename for x in all_ if not x.is_dir()
                     and os.path.getsize(os.path.join(folder, *x.filename.split("/"))) != x.file_size]
    except (OSError, zipfile.BadZipFile, EOFError, NotImplementedError, RuntimeError, zlib.error) as e:
        return f"the runner could not be unpacked into {folder} whole ({getattr(e, 'strerror', None) or e})"
    return f"{len(short)} file(s) of the runner do not read back whole in {folder}, {short[0]} first" if short else ""


def zip_names(archive: str) -> list[str]:
    import zipfile
    try:
        with zipfile.ZipFile(archive) as z:
            return sorted(x.filename.rstrip("/") for x in z.infolist())
    except (OSError, zipfile.BadZipFile):
        return []  # unpack_zip says why


# The runner's service on Windows, made by this tool itself and never by the runner's own installer. Its account is the one
# Windows keeps for that one service: no password, no administrator, shared with nothing, gone with the service.
SERVICE_NAME_RE = r"actions\.runner\.[A-Za-z0-9._-]{1,66}"
SERVICE_READ = ("$ErrorActionPreference = 'Stop'; $s = @(Get-CimInstance Win32_Service -Filter \"Name='@NAME@'\"); 'services=' + $s.Count; "
                "foreach ($x in $s) { 'State=' + $x.State; 'StartMode=' + $x.StartMode; 'StartName=' + $x.StartName; 'PathName=' + $x.PathName }")
SERVICE_RUNS = ("Running", "Start Pending", "Stop Pending", "Continue Pending", "Pause Pending", "Paused")


def service_path(folder: str, name: str) -> str:
    """What Windows starts: the runner's own service program, in quotes whatever the folder is called, and its one argument."""
    return f'"{ntpath.join(folder, "bin", "RunnerService.exe")}" "{name}"'


def service_sid(name: str) -> str:
    """G8.47: the number Windows gives the account of one service. It comes from the name alone, so the folder's access list can
    name the account before the service is there; `sc.exe showsid` prints the same."""
    if not re.fullmatch(SERVICE_NAME_RE, name):
        raise ValueError(f"not a service name of this tool: {name!r}")
    d = hashlib.sha1(name.upper().encode("utf-16-le"), usedforsecurity=False).digest()
    return "S-1-5-80-" + "-".join(str(int.from_bytes(d[i:i + 4], "little")) for i in range(0, 20, 4))


def service_read(host: Host, name: str, shell: str = "powershell.exe") -> tuple[str, dict]:
    """G8.47: one service as Windows holds it: ("gone", {}), ("running" or "stopped", what was read), or ("unread", {"why"}).
    Read through WMI, whose words are the same in every language of Windows; `sc query` is not."""
    if not re.fullmatch(SERVICE_NAME_RE, name):
        raise ValueError(f"not a service name of this tool: {name!r}")
    rc, out = host.run([shell, "-NoProfile", "-NonInteractive", "-Command", SERVICE_READ.replace("@NAME@", name)])
    got = named_answers(out)
    if rc == 0 and got.get("services") == "0":
        return "gone", {}
    if rc != 0 or got.get("services") != "1" or not (got.get("State") in SERVICE_RUNS or got.get("State") == "Stopped"):
        return "unread", {"why": powershell_why(rc, out)}
    return ("stopped" if got["State"] == "Stopped" else "running"), got


def make_service(host: Host, folder: str, name: str) -> str:
    """G8.47: makes and starts the runner's service; "" or why not. One of that name that is there already is not touched.
    Read back: its account, its program and that it starts with the computer, before it is started."""
    kind, got = service_read(host, name)
    if kind != "gone":
        return (f"whether the service {name} is there could not be read ({got['why']})" if kind == "unread" else
                f"a service named {name} is there already, and this tool's record does not name it, so it was not touched")
    account = f"NT SERVICE\\{name}"
    for words in (["create", name, "binPath=", service_path(folder, name), "start=", "delayed-auto", "obj=", account],
                  ["failure", name, "reset=", "86400", "actions=", "restart/1000/restart/60000/restart/60000"]):
        rc, out = host.run(["sc.exe", *words])
        if rc != 0:
            return f"the service {name} could not be set up ({code_words('sc', rc, out, last_line(out)[:160])})"
    kind, got = service_read(host, name)
    if kind != "stopped" or (got.get("StartName") or "").lower() != account.lower() or got.get("StartMode") != "Auto" \
            or got.get("PathName") != service_path(folder, name):
        return f"the service {name} does not read as set ({kind}: {', '.join(f'{k} {v}' for k, v in got.items()) or 'not there'}), so it was not started"
    rc, out = host.run(["sc.exe", "start", name])
    kind, got = service_read(host, name)
    return "" if kind == "running" else f"the service {name} was started and reads {kind} ({code_words('sc', rc, out, last_line(out)[:160])})"


SC_DENIED, SC_ABSENT, SC_MARKED = 5, 1060, 1072  # Windows' own numbers: access denied, no such service, marked for deletion already
ADMIN_AGAIN = (". Your next step: close this terminal, open a new one with administrator rights (right-click Terminal in the Start "
               "menu, then Run as administrator), and run the same command there")


def service_away(host: Host, folder: str, name: str, wait_s: int = 90, poll_s: float = 2) -> str:
    """G8.47: stops and deletes the runner's service, and reads it gone; "" or why not. Only where it runs this tool's own
    folder: a service of that name for another program is not touched. R344: what Windows answered is said as it was: a thing it
    refused to do was not done. Whether the service is there is read by service_read alone."""
    kind, got = service_read(host, name)
    if kind == "gone":
        return ""
    if kind == "unread":
        return f"whether the service {name} is there could not be read ({got['why']}), so it was not touched"
    if got.get("PathName") != service_path(folder, name):
        return f"the service {name} runs {got.get('PathName') or 'a program that could not be read'}, which is not this tool's, so it was not touched"
    if kind == "running":
        rc, out = host.run(["sc.exe", "stop", name])
        if rc == SC_DENIED:  # refused, so there is no stop to wait for
            kind, got = service_read(host, name)
            if kind in ("running", "unread"):
                return (f"Windows refused to stop the service {name} ({code_words('sc', rc, out, last_line(out)[:160])}), "
                        + ("so it still runs and" if kind == "running" else f"and whether it runs could not be read ({got['why']}), so it")
                        + " was not removed" + ADMIN_AGAIN)
        end = time.monotonic() + wait_s
        while kind == "running" and time.monotonic() < end:
            time.sleep(poll_s)
            kind, got = service_read(host, name)
        if kind not in ("stopped", "gone"):
            return (f"the service {name} did not stop within {wait_s} seconds ({code_words('sc', rc, out, last_line(out)[:160])}; it reads "
                    f"{got.get('State') or got.get('why')}), so it was not deleted")
    rc, out = host.run(["sc.exe", "delete", name]) if kind == "stopped" else (0, "")
    kind, got = service_read(host, name)
    if kind == "gone":
        return ""
    said_so = code_words("sc", rc, out, last_line(out)[:160])
    if late(out):
        return f"the service {name} was not read gone ({said_so})"
    if rc not in (0, SC_ABSENT, SC_MARKED):
        return (f"Windows refused to remove the service {name} ({said_so}), so it was not removed" + (ADMIN_AGAIN if rc == SC_DENIED else ""))
    if kind == "unread":
        return f"whether the service {name} was removed could not be read ({got['why']})"
    if rc == SC_ABSENT:
        return f"whether the service {name} was removed could not be read: {said_so}, and Windows' list of services still names it"
    return (f"Windows took the removal of the service {name} and still lists it ({said_so}). Windows keeps a deleted service until every "
            "program that looks at it is closed, the Services window among them, or until a restart")


def admin_terminal(host: Host, shell: str = "powershell.exe") -> tuple[str, str]:
    """G8.49, G8.74: does this terminal have administrator rights on Windows? ("yes", ""), ("no", "") or ("unread", why). Read from
    the rights this run really has, not from whether the account is an administrator's: its level by number, and then whether its
    Administrators group is one it may use. A token made by runas /trustlevel (Basic User) reads High with that group there for
    deny only (seen 2026-12-16 on Windows 11). Windows answers that by the group's number in any language."""
    rc, out = host.run(["whoami.exe", "/groups", "/fo", "csv", "/nh"])
    levels = [int(x) for x in re.findall(r'"S-1-16-(\d+)"', str(out))]
    if rc != 0 or len(levels) != 1:
        return "unread", code_words("whoami", rc, out, last_line(out)[:160])
    if levels[0] < 12288:
        return "no", ""
    rc, out = host.run([shell, "-NoProfile", "-NonInteractive", "-Command",
                        "$ErrorActionPreference = 'Stop'; 'admin=' + ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]"
                        f"::GetCurrent()).IsInRole([Security.Principal.SecurityIdentifier]::new('{SID_ADMINS}'))"])
    said = {"True": "yes", "False": "no"}.get(named_answers(out).get("admin")) if rc == 0 else None
    return (said, "") if said else ("unread", powershell_why(rc, out))


# The runner's service writes to Windows' Application log under this name, which only an administrator can put there. Without
# it a service with few rights ends at its first line, so setup puts it there itself and starts no program of the runner for it.
LOG_SOURCE = "ActionsRunnerService"
LOG_KEY = f"HKLM:\\SYSTEM\\CurrentControlSet\\Services\\EventLog\\Application\\{LOG_SOURCE}"


def log_source(host: Host, do: str = "", shell: str = "powershell.exe") -> tuple[str, str]:
    """G8.49: the name in the Application log: ("there", ""), ("gone", "") or ("unread", why). With `do` "make" or "take", that is
    done first, and what is said is what is read afterwards. Only a name the record says setup made is ever taken away."""
    step = {"": "", "make": f"[Diagnostics.EventLog]::CreateEventSource('{LOG_SOURCE}', 'Application'); ",
            "take": f"[Diagnostics.EventLog]::DeleteEventSource('{LOG_SOURCE}'); "}[do]
    rc, out = host.run([shell, "-NoProfile", "-NonInteractive", "-Command",
                        f"$ErrorActionPreference = 'Stop'; {step}'there=' + (Test-Path -LiteralPath '{LOG_KEY}')"], timeout=60)
    said = {"True": "there", "False": "gone"}.get(named_answers(out).get("there")) if rc == 0 else None
    return (said, "") if said else ("unread", powershell_why(rc, out))


# The watch on Windows: a task of the person's own in Windows' Task Scheduler. By itself Windows starts no task on battery,
# and ends one when the plug is pulled: both are turned off here, or a laptop's watch would stop without a word.
TASK_NAME = "Windstorm Repo Minions watch"
TASK_LOGONS = {"signed in": ("InteractiveToken", 3), "always": ("S4U", 2)}  # "always": signed in or not, no password kept
TASK_OPEN = ("$ErrorActionPreference = 'Stop'; $s = New-Object -ComObject Schedule.Service; $s.Connect(); $f = $s.GetFolder('\\'); "
             "$n = " + "'" + TASK_NAME + "'; ")
TASK_READ = (TASK_OPEN + "$t = @($f.GetTasks(1) | Where-Object { $_.Name -eq $n }); 'tasks=' + $t.Count; foreach ($x in $t) { "
             "$d = $x.Definition; $g = $d.Settings; $u = $d.Principal.UserId; "
             "if ($u -notlike 'S-1-*') { $u = (New-Object Security.Principal.NTAccount $u).Translate([Security.Principal.SecurityIdentifier]).Value }; "
             "'User=' + $u; 'Logon=' + $d.Principal.LogonType; 'Level=' + $d.Principal.RunLevel; 'Enabled=' + $x.Enabled; "
             "'Batteries=' + (-not $g.DisallowStartIfOnBatteries) + (-not $g.StopIfGoingOnBatteries); 'Limit=' + $g.ExecutionTimeLimit; "
             "'Every=' + (@($d.Triggers | ForEach-Object { $_.Repetition.Interval } | Where-Object { $_ }) -join ','); "
             "'Actions=' + $d.Actions.Count; $c = $d.Actions.Item(1); "
             "'Program=' + [Uri]::EscapeDataString($c.Path); 'Arguments=' + [Uri]::EscapeDataString($c.Arguments); 'State=' + $x.State }")


def task_xml(sid: str, program: str, tool: str, every_s: int, runs: str, now: dt.datetime) -> str:
    """G8.48: the watch's task in the Task Scheduler's own form, in plain ASCII (any other letter as its number), so no code page
    changes a folder's name on the way. `runs` is a key of TASK_LOGONS; `now` is this computer's own time, as Windows takes it."""
    start = ("<LogonTrigger><UserId>" + sid + "</UserId></LogonTrigger>" if runs == "signed in" else
             f"<BootTrigger><Delay>PT{FIRST_PASS_S}S</Delay></BootTrigger>")
    text = ("<Task version='1.2' xmlns='http://schemas.microsoft.com/windows/2004/02/mit/task'>"
            f"<RegistrationInfo><Description>Windstorm Repo Minions watch, every {every_s // 60} minutes</Description></RegistrationInfo>"
            f"<Triggers>{start}<TimeTrigger><Repetition><Interval>PT{every_s // 60}M</Interval></Repetition>"
            f"<StartBoundary>{now.strftime('%Y-%m-%dT%H:%M:%S')}</StartBoundary></TimeTrigger></Triggers>"
            f"<Principals><Principal id='Author'><UserId>{sid}</UserId><LogonType>{TASK_LOGONS[runs][0]}</LogonType>"
            "<RunLevel>LeastPrivilege</RunLevel></Principal></Principals>"
            "<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>"
            "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>"
            f"<StartWhenAvailable>true</StartWhenAvailable><ExecutionTimeLimit>PT{WATCH_PASS_S}S</ExecutionTimeLimit></Settings>"
            f"<Actions Context='Author'><Exec><Command>{html.escape(program)}</Command>"
            f"<Arguments>{html.escape(task_arguments(tool))}</Arguments></Exec></Actions></Task>")
    return text.encode("ascii", "xmlcharrefreplace").decode("ascii")


def task_arguments(tool: str) -> str:
    return f'-I "{tool}" watch'


def task_read(host: Host, shell: str = "powershell.exe") -> tuple[str, dict]:
    """G8.48: the watch's task as Windows holds it: ("gone", {}), ("there", what was read) or ("unread", {"why"})."""
    rc, out = host.run([shell, "-NoProfile", "-NonInteractive", "-Command", TASK_READ], timeout=60)
    got = named_answers(out)
    if rc == 0 and got.get("tasks") == "0":
        return "gone", {}
    if rc != 0 or got.get("tasks") != "1" or "State" not in got:
        return "unread", {"why": powershell_why(rc, out)}
    return "there", dict(got, Program=urllib.parse.unquote(got["Program"]), Arguments=urllib.parse.unquote(got["Arguments"]))


def same_seconds(text: str, seconds: int) -> bool:
    """One of Windows' lengths of time (PT5M, PT300S, PT1H): the same time may come back in another form."""
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", text or "")
    return bool(m) and sum(int(n or 0) * k for n, k in zip(m.groups(), (86400, 3600, 60, 1))) == seconds


def make_task(host: Host, sid: str, program: str, tool: str, every_s: int, runs: str, now: dt.datetime,
              shell: str = "powershell.exe") -> str:
    """G8.48: makes the watch's task and reads it back; "" or why not. One of that name that is there already is not touched,
    by Windows' own answer too (2: make it new, never over another)."""
    kind, got = task_read(host, shell)
    if kind != "gone":
        return (f"whether the task {TASK_NAME} is there could not be read ({got['why']})" if kind == "unread" else
                f"a task named {TASK_NAME} is there already, and this tool's record does not name it, so it was not touched")
    put = (TASK_OPEN + f"$x = {ps_quote(task_xml(sid, program, tool, every_s, runs, now))}; "
           f"$null = $f.RegisterTask($n, $x, 2, $null, $null, {TASK_LOGONS[runs][1]}, $null); 'made'")
    rc, out = host.run([shell, "-NoProfile", "-NonInteractive", "-Command", put], timeout=60)
    if rc != 0:
        return f"the task {TASK_NAME} could not be made ({powershell_why(rc, out)})"
    kind, got = task_read(host, shell)
    want = {"User": sid, "Logon": str(TASK_LOGONS[runs][1]), "Level": "0", "Enabled": "True", "Batteries": "TrueTrue", "Actions": "1",
            "Program": program, "Arguments": task_arguments(tool)}
    wrong = task_wrong(got, want, every_s)
    if kind != "there" or wrong:
        return (f"the task {TASK_NAME} does not read as set (" + (got.get("why") or ("it is gone" if kind == "gone" else
                ", ".join(f"{k}: {got.get(k)}" for k in wrong))) + ")")
    return ""


def task_wrong(got: dict, want: dict, every_s: int) -> list[str]:
    """What of the watch's task does not read as set: each name that differs."""
    return ([k for k, v in want.items() if got.get(k) != v]
            + [k for k, v in (("Limit", WATCH_PASS_S), ("Every", every_s)) if not same_seconds(got.get(k, ""), v)])


def task_away(host: Host, tool: str, shell: str = "powershell.exe") -> str:
    """G8.48: takes the watch's task away and reads it gone; "" or why not. Only one that runs this tool's own copy."""
    kind, got = task_read(host, shell)
    if kind == "gone":
        return ""
    if kind == "unread":
        return f"whether the task {TASK_NAME} is there could not be read ({got['why']}), so it was not touched"
    if got["Actions"] != "1" or got["Arguments"] != task_arguments(tool):
        return f"the task {TASK_NAME} runs {got['Program']} {got['Arguments']}, which is not this tool's, so it was not touched"
    rc, out = host.run([shell, "-NoProfile", "-NonInteractive", "-Command", TASK_OPEN + "$f.DeleteTask($n, 0); 'deleted'"], timeout=60)
    kind, got = task_read(host, shell)
    if kind == "gone":
        return ""
    if late(out):
        return f"the task {TASK_NAME} was not read gone ({powershell_why(rc, out)})"
    if rc != 0:
        return f"Windows refused to remove the task {TASK_NAME} ({powershell_why(rc, out)}), so it was not removed"
    return (f"whether the task {TASK_NAME} was removed could not be read ({got['why']})" if kind == "unread" else
            f"Windows took the removal of the task {TASK_NAME} and still lists it ({powershell_why(rc, out)})")


# ---------------------------------------------------------------------------------------------------- setup on Windows

WINDOWS_ROOT = "windstorm-repo-minions"  # straight under the drive Windows is on: a job's own paths there are long
WINDOWS_FILES = (".runner", ".credentials", ".credentials_rsaparams")  # what the runner's registration leaves, the login among it
# What the runner's own configuration gets of this run's environment, by name (R143): Windows' own places, nothing else of the
# person's. The registration token goes beside them, never in the words of a command.
TOOL_FILES = ("hold.py", "minions.py")  # R295: the writer first, so the copy never stands there without the file it loads
WINDOWS_ENV = ("SystemRoot", "SystemDrive", "windir", "ComSpec", "TEMP", "TMP", "ProgramData", "ProgramFiles", "COMPUTERNAME", "OS",
               "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "USERPROFILE")


def windows_places(host: Host, repo: str) -> dict[str, str]:
    """G8.52: every folder setup makes on Windows, each with an access list of its own (windows_may)."""
    root = os.path.join((host.environ().get("SystemDrive") or "C:") + os.sep, WINDOWS_ROOT)
    return {"root": root, "tool": os.path.join(root, "tool"), "records": os.path.join(root, "records"), "seen": os.path.join(root, "seen"),
            "download": os.path.join(root, "download"), "runner": os.path.join(root, repo.replace("/", "-"))}


def windows_hooks(places: dict) -> dict[str, str]:
    return {"STARTED": os.path.join(places["tool"], "job-started.ps1"), "COMPLETED": os.path.join(places["tool"], "job-completed.ps1")}


def hook_texts_windows(places: dict) -> dict[str, bytes]:
    """The two job hooks as this version writes them, by their path."""
    hooks, seen = windows_hooks(places), os.path.join(places["seen"], os.path.basename(places["runner"]))
    return {hooks["STARTED"]: job_started_ps1(places["records"], seen, WATCH_EVERY_S),
            hooks["COMPLETED"]: job_completed_ps1(places["runner"], places["records"])}


def settings_lines_windows(places: dict, setting: str) -> list[str]:
    """What setup writes into the runner's own settings file: its two hooks, and script files allowed where nothing says otherwise."""
    return ([f"ACTIONS_RUNNER_HOOK_JOB_{k}={v}" for k, v in windows_hooks(places).items()]
            + (["=".join(PS_SETTING)] if setting == "default" else []))


def windows_may(person: str, service: str) -> dict[str, dict]:
    """G8.52: who beside SYSTEM and administrators may do what. The tool's copy and the job hooks are read by every account and
    changed by none: the service runs the hooks, the person's task the copy. The record of jobs is the service's to write and
    the person's to read; the watch's word the other way round. The runner's own folder is the service's alone, and the
    download is nobody's: what was checked there cannot be changed by a program of the person's before it is unpacked."""
    return {"root": {SID_USERS: READ}, "tool": {SID_USERS: READ}, "records": {service: CHANGE, person: READ},
            "seen": {person: CHANGE, service: READ}, "download": {}, "runner": {service: CHANGE}}


def service_name(repo: str, runner: str) -> str:
    """The runner's own form, in the signs a service's name may have here, at most 80."""
    return re.sub(r"[^A-Za-z0-9._-]", "-", f"actions.runner.{repo.replace('/', '-')}.{runner}")[:80].rstrip(".")


def person_sid(host: Host) -> tuple[str, str]:
    """The account number of the person this command runs as: (number, "") or ("", why)."""
    rc, out = host.run(["whoami.exe", "/user", "/fo", "csv", "/nh"])
    got = re.findall(r'"(S-1-[0-9-]+)"', str(out))
    return (got[0], "") if rc == 0 and len(got) == 1 else ("", code_words("whoami", rc, out, last_line(out)[:160]))


def files_access(host: Host, paths: list[str], may: dict, shell: str = "powershell.exe", owners: tuple = (SID_ADMINS, SID_SYSTEM)) -> str:
    """G8.52: "" where each file can be opened by those of its folder's list and by nobody else, and is an administrator's or
    the system's own; or what was read. Every file setup puts down is read so before anything uses it."""
    rc, out = host.run([shell, "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference = 'Stop'; foreach ($p in "
                        + ", ".join(ps_quote(p) for p in paths) + ") { (Get-Acl -LiteralPath $p).Sddl }"])
    got = [read_access(x.rstrip("\r")) for x in lines_of(str(out)) if x.strip(BLANKS + "\r")]
    if rc != 0 or len(got) != len(paths) or None in got:
        return f"who may open {paths[0]} could not be read ({powershell_why(rc, out)})"
    for path, (owner, _, rules) in zip(paths, got):
        if owner not in owners or any(r[0] != "A" for r in rules) or {r[2:] for r in rules} != folder_access_wanted(may):
            return (f"{path} does not read as its folder's: its owner is {owner}, its list "
                    + (", ".join("/".join(r) for r in rules) or "empty"))
    return ""


def put_file(path: str, data: bytes) -> str:
    """One new file of setup's on Windows, written once and read back byte for byte; "" or why not."""
    try:
        with open(path, "xb") as f:
            f.write(data)
        with open(path, "rb") as f:
            return "" if f.read() == data else f"{path} does not read back as written"
    except OSError as e:
        return f"{path} could not be written ({e.strerror or e})"


def windows_setup_lines(repo: str, places: dict, setting: str, system: str = "Windows 11") -> list[str]:
    """G8.52: what the person reads before anything is made on Windows, with what this version leaves out."""
    return [f"This makes one runner for {repo} here: a Windows service that starts with this computer and runs the repository's "
            f"jobs. Whoever can change a workflow in {repo} decides what runs.",
            "The service has an account of its own, which Windows keeps for it alone: no password, not an administrator. It can open "
            "what this computer lets every account open, and nothing that is yours alone.",
            *(["S" + not_walked_here(system)[1:] + "."] if not_walked_here(system) else [WIN_TEN_NOT_WALKED]),
            WIN_NO_LIMIT,
            WIN_NO_PASSWORD,
            *([SCRIPTS_BEFORE_SETUP] if setting == "default" else []),
            f"A task of yours reads every {WATCH_EVERY_S // 60} minutes whether {repo} is still private, while you are signed in. "
            + WIN_NOT_SIGNED_IN,
            f"Your administrator rights are used in this run alone, for the service, its account, one name in Windows' Application log, and "
            f"the folder {places['root']}, where everything is.",
            f"Nothing in {repo} is changed, and no job moves by itself: a job comes here when its workflow says runs-on: [{our_label('Windows')}].",
            f"{C0}uninstall {repo}{C1} takes it all off this computer and off GitHub, and keeps your record of what was done."]


WIN_NO_LIMIT = ("This version sets no limit on Windows: a job can use all of this computer's processors, memory and disk. It does not "
                "hold off sleep either: a job is lost when this computer goes to sleep.")
WIN_TEN_NOT_WALKED = "Setup was tried on Windows 11 alone; Windows 10 was not tried yet."  # G8.66 (R316): said on Windows 11 too
WIN_NO_PASSWORD = ("This tool never asks for your Windows password and keeps none: the service's account has no password, and the "
                   "watch's task runs with your own sign-in.")  # G8.66 (R316)
SCRIPTS_BEFORE_SETUP = ("Windows blocks script files by default. The runner needs them, so setup allows them for the runner's own programs, jobs "
                        "included; the setting for you and for every other program stays as it is.")


def left_on_windows(host: Host) -> tuple[list[str], str]:
    """G8.52, G8.55: what carries this tool's names on this computer, for a record that names no setup, and what was not read."""
    root = windows_places(host, "")["root"]
    folder, folder_why = there_or_why(root)  # never "not there" for a name that could not be read
    task, got = task_read(host)
    unread = ([f"the folder {root} is there could not be read ({folder_why})"] if folder is None else []) + \
        ([f"the task {TASK_NAME} is there could not be read ({got['why']})"] if task == "unread" else [])
    return ([x for x in (f"the folder {root}" if folder else "", f"the task {TASK_NAME}" if task == "there" else "") if x],
            "; whether ".join(unread))


def windows_ready(host: Host, repo: str, places: dict, rep: Report) -> dict | None:
    """G8.52: everything setup reads on Windows before it asks or makes anything; None after a stop. Each read has three
    answers, and one that was not read is a stop, never a yes."""
    if not has_admin_terminal(host, rep):
        return None
    runs_with = "pwsh.exe" if host.which("pwsh.exe") else "powershell.exe"  # as GitHub's runner chooses
    setting, why = script_setting(host, runs_with)
    if setting in ("blocked", "unread"):
        rep.stop((f"script files are blocked here by {why}, and the runner starts every step of a job as one. That setting is not this "
                  "tool's to change" if setting == "blocked" else f"whether Windows lets script files run could not be read ({why})")
                 + f". {nothing_changed()}")
        return None
    person, why = person_sid(host)
    if not person:
        rep.stop(f"the number of your account could not be read ({why}). {nothing_changed()}. Run the same command again")
        return None
    source, source_why = log_source(host)
    there, unread = left_on_windows(host)
    if unread or source == "unread":
        rep.stop(f"whether {unread or f'the name {LOG_SOURCE} in the Application log is there could not be read ({source_why})'}. {nothing_changed()}. "
                 "Run the same command again")
        return None
    if there:
        rep.stop(f"{' and '.join(there)} is here already, and this tool's record names no setup on this computer, so it was not touched. "
                 f"{nothing_changed()}. Your next step: look at what it is; if you do not need it, remove it; then run the same command again."
                 + other_record(host))
        return None
    return {"setting": setting, "person": person, "source": source}


def windows_note(host: Host, repo: str, **what) -> None:
    """G8.52: what is about to be made goes into the record first, so a cut setup is found and taken away."""
    known = load_state(host)
    known.setdefault("setting_up", {}).setdefault(repo, {}).update(what)
    save_state(host, known)


def register_on_windows(gh: GitHub, host: Host, repo: str, folder: str, name: str, labels: list[str]) -> str:
    """G8.52: the runner's own configuration, for this one repository with only our labels; "" or why not. It writes its login
    file sealed for this computer, into the folder whose list was read back before."""
    token, why = registration_token(gh, host, repo)
    if not token:
        return why
    env = {k: v for k, v in host.environ().items() if k.upper() in {x.upper() for x in WINDOWS_ENV}}
    never_from_here(env, "nt")
    env["PATH"] = os.pathsep.join(windows_folders())
    rc, out = host.run_env([os.path.join(folder, "bin", "Runner.Listener.exe"), "configure", "--unattended", "--url", f"https://github.com/{repo}",
                            "--name", name, "--labels", ",".join(labels), "--no-default-labels", "--work", "_work"],
                           {**env, "ACTIONS_RUNNER_INPUT_TOKEN": token}, folder)
    out = mask(out, token)
    missing = [x for x in WINDOWS_FILES if not os.path.isfile(os.path.join(folder, x))]
    if rc != 0 or missing:
        return f"the runner's configuration failed ({code_words('it', rc, out, tail(out))}{'; not there: ' + ', '.join(missing) if missing else ''})"
    return ""


def windows_writes(gh: GitHub, host: Host, repo: str, places: dict, ready: dict, name: str, labels: list[str], rep: Report) -> bool:
    """G8.52: setup's road on Windows from its first write; False at the first step that does not read back as wanted. The
    order is the promise: each folder has its list before anything is in it, the hooks stand before the runner can take a
    job, and the service starts last but for the watch, without whose word the hook refuses every job."""
    def no(why: str) -> bool:
        rep.stop(why)
        return False
    service = service_name(repo, name)
    may = windows_may(ready["person"], service_sid(service))
    rel = runner_release(gh, repo, host, rep)
    if rel is None:
        return False
    for what in ("root", "tool", "records", "seen", "download", "runner"):
        windows_note(host, repo, **{what: places[what]})
        journal(host, "folder", f"{places[what]} with its own access list")
        kind, why = own_folder(host, places[what], may[what])
        if kind != "made":
            return no(why)
    rep.ok(f"{places['root']} is made; only this computer's administrators and the runner's own account can open the runner's folder in it (read back)")
    hooks = windows_hooks(places)
    copies = tool_files(places)
    journal(host, "write", f"{', '.join(copies)} and the two job hooks beside them")
    windows_note(host, repo, hooks_written=sorted(hashlib.sha256(x).hexdigest() for x in hook_texts_windows(places).values()))  # R319
    for path, data in (*copies.items(), *hook_texts_windows(places).items()):
        why = put_file(path, data)
        if why:
            return no(why)
    why = files_access(host, [*copies, *hooks.values()], may["tool"])
    if why:
        return no(why)
    archive = os.path.join(places["download"], rel["filename"])
    journal(host, "download", rel["url"])
    try:
        host.fetch_to(rel["url"], archive)
        got = sha256_file(archive)
    except Exception as e:  # noqa: BLE001
        return no(f"could not download the runner: {e}")
    if got != rel["sha256"]:
        return no("the downloaded runner's checksum is not the one GitHub publishes: nothing of it was unpacked")
    why = put_file(os.path.join(places["tool"], RUNNER_LIST), "\n".join(zip_names(archive)).encode("utf-8"))  # G8.53: read at uninstall
    if why:
        return no(why)
    journal(host, "unpack", places["runner"])
    why = unpack_zip(archive, places["runner"])
    if why:
        return no(why)
    try:
        os.remove(archive)
        os.rmdir(places["download"])
    except OSError as e:
        return no(f"the download could not be taken away again ({e.strerror or e})")
    rep.ok(f"downloaded {rel['filename']}, checksum checked, unpacked fresh into {places['runner']}")
    lines = settings_lines_windows(places, ready["setting"])
    why = put_file(os.path.join(places["runner"], ".env"), ("\r\n".join(lines) + "\r\n").encode("utf-8"))
    if why:
        return no(why)
    windows_note(host, repo, registering=True)
    journal(host, "register", f"{repo} as {name} with labels {','.join(labels)}")
    why = register_on_windows(gh, host, repo, places["runner"], name, labels) or files_access(
        host, [os.path.join(places["runner"], x) for x in WINDOWS_FILES], may["runner"])
    if why:
        return no(why)
    rep.ok(f"registered to {repo} only, as {name}, labels {', '.join(labels)} (no default labels); its login file can be opened by the runner's "
           "own account and administrators alone (read back)")
    if ready["source"] == "gone":
        windows_note(host, repo, log_source=True)
        journal(host, "log", f"the name {LOG_SOURCE} in Windows' Application log")
        kind, why = log_source(host, "make")
        if kind != "there":
            return no(f"the name {LOG_SOURCE} could not be put into Windows' Application log" + (f" ({why})" if why else ""))
    windows_note(host, repo, unit=service)
    journal(host, "service", service)
    why = make_service(host, places["runner"], service)
    if why:
        return no(why)
    rep.ok(f"the service {service} runs under an account of its own and starts with this computer (read back)")
    quiet = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    windows_note(host, repo, task=True)
    journal(host, "task", TASK_NAME)
    why = make_task(host, ready["person"], quiet if os.path.isfile(quiet) else sys.executable,
                    os.path.join(places["tool"], "minions.py"), WATCH_EVERY_S, "signed in",
                    host.now().astimezone().replace(tzinfo=None))
    if why:
        return no(why)
    rep.ok(f"the watch runs every {WATCH_EVERY_S // 60} minutes while you are signed in (the task {TASK_NAME}, read back)")
    data = load_state(host)
    entry = (data.get("setting_up") or {}).pop(repo)
    if not data["setting_up"]:
        data.pop("setting_up")
    entry.pop("registering", None)
    data.setdefault("runners", {})[repo] = {**entry, "version": rel["version"], "hooks": places["tool"],
                                            "time": host.now().strftime("%Y-%m-%dT%H:%M:%SZ")}
    data["watch"] = {"every_s": WATCH_EVERY_S}
    data["skill_from"] = skill_from(tool_path())
    save_state(host, data)
    return True


def tool_files(places: dict) -> dict[str, bytes]:
    """What the watch's task runs, by its place in the tool's folder: this file, and the writer of hold files it loads (R295)."""
    out = {}
    for name in TOOL_FILES:
        with open(os.path.join(os.path.dirname(tool_path()), name), "rb") as f:
            out[os.path.join(places["tool"], name)] = f.read()
    return out


def windows_again(host: Host, repo: str, mine: dict, rep: Report, interactive: bool) -> int:
    """R319 (G4.17): setup run again on a Windows computer that is set up: this version's two job hooks and the copy of the
    tool that the watch runs take the old ones' place, and nothing else is touched. Everything is read before anything is
    asked; each file is written beside the old one, its access list read back, and moved over it in one step, so a job that
    runs meanwhile meets the old hook whole or the new one whole. A hook whose text no setup here wrote stays, and is said."""
    places = {**windows_places(host, repo), **{k: v for k, v in (("runner", mine.get("folder")), ("tool", mine.get("tool"))) if v}}
    hooks, wrote, new = hook_texts_windows(places), set(mine.get("hooks_written") or []), {}
    for path, data in (*hooks.items(), *tool_files(places).items()):
        try:
            with open(path, "rb") as f:
                was = f.read()
        except FileNotFoundError:
            was = None
        except OSError as e:
            rep.stop(f"{path} could not be read ({e.strerror or e}), so whether it is this version's is not known. {nothing_changed()}. Settle what "
                     "it says, then run the same command again")
            return rep.code()
        if was is not None and was != data and path in hooks and hashlib.sha256(was).hexdigest() not in wrote:
            aside = f"{path}.kept-{host.now().strftime('%Y%m%dT%H%M%SZ')}"
            move = cmd(f"Move-Item -LiteralPath {ps_quote(path)} -Destination {ps_quote(aside)}")
            rep.stop(f"{path} is not as this tool wrote it, so it was left as it is, and this version's job hook is not in its place. "
                     f"{nothing_changed()}. Your next step moves it aside under a dated name, yours to read, in PowerShell with administrator "
                     f"rights; then run the same command again, as a job finds no hook until then: {move}")
            return rep.code()
        if was != data:
            new[path] = data
    if not new:
        rep.ok(f"a runner for {repo} is set up here already, and both job hooks and the copy the watch runs are this version's ({VERSION}). "
               f"{nothing_changed()}; {C0}status{C1} says how it stands")
        return rep.code()
    if not has_admin_terminal(host, rep):
        return rep.code()
    person, why = person_sid(host)
    if not person:
        rep.stop(f"the number of your account could not be read ({why}). {nothing_changed()}. Run the same command again")
        return rep.code()
    names = ", ".join(os.path.basename(x) for x in new)
    if not persons_own_eyes(host, rep, [
            f"A runner for {repo} is set up here already. This puts this version's ({VERSION}) {names} in the place of what is in {places['tool']}: "
            "the two job hooks and the copy of this tool that the watch runs, where they are another version's or not there.",
            "Each takes its place in one step, so a job that runs now meets the old one whole or the new one whole. The runner, its service, its "
            "login and its place on GitHub are not touched.",
            "Your administrator rights are used in this run alone, for that folder."], interactive, f"{C0}{tool_cmd()} setup {repo}{C1}"):
        return rep.code()
    may = windows_may(person, service_sid(mine["unit"]))["tool"]
    # kept before the first move, the old sums with the new: a run cut after a move leaves no hook that this tool does not know
    note_setting(host, repo, "hooks_written", sorted(wrote.union(hashlib.sha256(x).hexdigest() for x in hooks.values())))
    for path, data in new.items():
        why = windows_in_place(host, path, data, may)
        if why:
            rep.stop(f"could not put this version's file in the place of {path}: {why}. What is there is whole. Settle what it says, then run the "
                     "same command again: what was done is read back, never done twice")
            return rep.code()
    known = load_state(host)
    known["skill_from"] = skill_from(tool_path())
    save_state(host, known)
    rep.ok(f"both job hooks and the copy the watch runs are this version's now ({VERSION})" if {*hooks, os.path.join(places["tool"], "minions.py")} <= set(new) else
           f"{names} {'is' if len(new) == 1 else 'are'} this version's now ({VERSION}), as the rest was already")
    rep.ok("the next job that starts or ends runs these hooks; the runner, its service and its login were not touched")
    return rep.code()


def windows_in_place(host: Host, path: str, data: bytes, may: dict) -> str:
    """R319: one file of the tool's folder on Windows, put in the old one's place in one step; "" or why not. The old one is
    whole until then, and nothing this did not finish stays beside it."""
    tmp = path + ".new"
    journal(host, "write", path)
    try:
        if os.path.lexists(tmp):
            os.remove(tmp)  # a cut run's: the folder is administrators' alone to write in
        why = put_file(tmp, data) or files_access(host, [tmp], may)
        if not why:
            put_in_place(tmp, path)
            with open(path, "rb") as f:
                return "" if f.read() == data else f"{path} does not read back as written"
    except OSError as e:
        why = str(e.strerror or e)
    try:
        os.remove(tmp)
    except FileNotFoundError:
        pass
    except OSError as e:
        why += f"; {tmp} is left there ({e.strerror or e})"
    return why


def has_admin_terminal(host: Host, rep: Report) -> bool:
    """G8.52: setup's stop on Windows where this terminal has no administrator rights, or that could not be read."""
    admin, why = admin_terminal(host)
    if admin != "yes":
        rep.stop(("this terminal has no administrator rights, and setup needs them for this one run" if admin == "no" else
                  f"whether this terminal has administrator rights could not be read ({why})")
                 + f". {nothing_changed()}. Your next step: open a terminal with administrator rights (right-click Terminal in the Start "
                 "menu, then Run as administrator) and run the same command there")
    return admin == "yes"


def setup_on_windows(repo: str, host: Host, gh: GitHub, rep: Report, interactive: bool | None = None, beside_live: bool = False) -> int:
    """G8.52: setup on Windows, joined from its parts. It reads everything first, then the person reads what it will do and
    presses Enter, and only then is anything made, each thing noted in the record before it is there."""
    entry = check_fresh_look(host, repo, rep)
    if entry is None or not check_gh_road(host, rep, repo) or not one_repository_here(host, repo, rep):
        return rep.code()
    data = load_state(host)
    if repo in {**(data.get("setting_up") or {}), **(data.get("runners") or {})}:
        cut = "a setup" if repo in (data.get("setting_up") or {}) else ""
        mine = (data.get("runners") or {}).get(repo) or {}
        cut = cut or ("an uninstall" if mine.get("held_for") == "uninstall" else "")
        if not cut:
            return windows_again(host, repo, mine, rep, host.isatty() if interactive is None else interactive)
        rep.stop(f"{cut} of {repo} here was cut part-way. {nothing_changed()}. Your next step: {C0}uninstall {repo}{C1} takes away what "
                 f"{'it made' if cut == 'a setup' else 'is still there'}; then setup again")
        return rep.code()
    survey_ = entry.get("survey") or {}
    if not check_beside_live(survey_, repo, beside_live, rep):
        return rep.code()
    places = windows_places(host, repo)
    free = host.disk_free(os.path.dirname(places["root"]))
    if not check_disk_floor(free[0] if free else None, rep, "no runner is set up"):
        return rep.code()
    ready = windows_ready(host, repo, places, rep)
    if ready is None:
        return rep.code()
    if not persons_own_eyes(host, rep, windows_setup_lines(repo, places, ready["setting"], survey_.get("os") or "Windows") + updates_ask(host, False), host.isatty() if interactive is None else interactive,
                            f"{C0}{tool_cmd()} setup {repo}{C1}"):
        return rep.code()
    labels = runner_labels(survey_)
    name = f"minions-{re.sub(r'[^A-Za-z0-9-]', '-', host.hostname())}"[:60]
    windows_note(host, repo, name=name, folder=places["runner"], labels=labels, windows=True, time=host.now().strftime("%Y-%m-%dT%H:%M:%SZ"))
    if not windows_writes(gh, host, repo, places, ready, name, labels, rep):
        rep.stop(f"setup of {repo} stopped part-way. No job is taken here without the watch. Your next step: {C0}uninstall {repo}{C1} takes away "
                 "what it made, read back; settle what the line above says; then setup again")
        return rep.code()
    both_sides_on_windows(gh, host, repo, name, service_name(repo, name), labels, rep)
    return rep.code()


def both_sides_on_windows(gh: GitHub, host: Host, repo: str, name: str, service: str, labels: list[str], rep: Report,
                          wait_s: int = 90, poll_s: float = 5) -> bool:
    """G8.52: GitHub lists the runner online with only our labels, and Windows says its service runs: both, or it is not said."""
    end, seen, here = time.monotonic() + wait_s, "", ""
    while True:
        s, r = read_runner(gh, repo, name)
        kind, got = service_read(host, service)
        here = {"gone": "is not there", "unread": f"was not read ({got.get('why')})"}.get(kind, f"reads {got.get('State')}")
        seen = f"lists {name} as {r.get('status')}" if r else (f"does not list {name}" if s == 200 else f"was not read ({answer_told(s, gh)})")
        if r and sorted(x.get("name") for x in r.get("labels", [])) != sorted(labels):
            rep.stop(f"GitHub lists {name} with labels that are not only ours ({', '.join(labels)}): remove the others on GitHub (the repository's "
                     f"Settings, then Actions, then Runners); {C0}status{C1} then says how it stands")
            return False
        if r and r.get("status") == "online" and kind == "running":
            rep.ok(f"both sides: GitHub lists {name} online with only our labels, and the service runs")
            return True
        if time.monotonic() >= end:
            rep.wait(f"GitHub {seen}; the service {here}. Run {C0}status{C1} in a few minutes")
            return False
        host.sleep(poll_s)


# ------------------------------------------------------------------------------------------- the watch's reads on Windows

NOT_READ = "not read"
WORKERS_HERE = ("$ErrorActionPreference = 'Stop'; foreach ($p in @(Get-CimInstance Win32_Process)) { "
                "if ($p.Name -eq 'Runner.Worker.exe') { 'worker=' + $p.ProcessId } }; 'read=whole'")


def windows_side(host: Host, mine: dict) -> tuple[str, list[int] | None, dt.datetime, str]:
    """G8.54: this computer's side as computer_side says it, on Windows: the service's word ("active" while it runs), the job
    processes (None, with why, when that was not read), when. Read with no administrator rights; a job program of another
    runner on this computer cannot be told from ours so, and counts."""
    kind, got = service_read(host, mine["unit"])
    word = {"unread": NOT_READ, "gone": "not there", "stopped": "stopped"}.get(
        kind, "active" if got.get("State") == "Running" else (got.get("State") or "").lower())
    rc, out = host.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WORKERS_HERE], timeout=60)
    lines = [x.rstrip("\r") for x in lines_of(str(out))]
    if rc != 0 or "read=whole" not in lines:
        return word, None, host.now(), powershell_why(rc, out)
    return word, [int(x[len("worker="):]) for x in lines if x.startswith("worker=")], host.now(), ""


TASK_AGAIN = (f"{C0}schtasks /run /tn \"{TASK_NAME}\"{C1} starts a pass now; if it does not come back, uninstall and setup again put the watch "
              "in place anew")


def service_afresh(mine: dict) -> str:
    """G8.55: the person's own step for the runner's service on Windows; it starts one that is stopped too."""
    return f"In PowerShell with administrator rights, {C0}Restart-Service {mine['unit']}{C1} starts this computer's runner afresh"


def hold_on_windows(repo: str, mine: dict) -> str:
    """G8.55: what ends a hold there: the watch's own lifts by itself, and one that a stopped uninstall left ends with it."""
    if mine.get("held_for") in (BATTERY_HOLD, DISK_HOLD):
        return "The watch lifts the hold by itself, on mains power and with enough free disk"
    if mine.get("held_for") == "drain":
        return f"{C0}resume {repo}{C1} lets jobs land here again"
    if mine.get("held_for") == "a restart":
        return f"The hold is for a restart (see its own line); {C0}resume {repo}{C1} lifts it now"
    return f"{C0}uninstall {repo}{C1} goes on where it stopped; then setup again lets jobs land here"


def held_lines_on_windows(host: Host, data: dict) -> list[tuple[str, str]]:
    """G8.55: as held_lines: what Windows holds now of the service and the task, and what status does not read."""
    differ, unread = held_on_windows(host, data)
    out = []
    if differ:
        out.append(("warn", f"not as setup made it, as Windows holds it now: {'; '.join(differ)}. Uninstall, then setup again, puts it in place anew"))
    if unread:
        out.append(("warn", f"could not read {'; '.join(unread)}, so this is not said to be as setup made it"))
    if not differ and not unread:
        out.append(("ok", "the runner's service and the watch's task are as setup made them, as Windows holds them now"))
    return out + runner_folder_lines(host, data)


def version_lacks(words: str) -> tuple[str, str]:
    """G8.76 (row R331): what this version does not do is said in one form, warn, never "ok": "ok" marks only what was read and
    found right (the maintainer's ruling, 2026-12-16)."""
    return "warn", f"this version does not {words}"


def runner_folder_lines(host: Host, data: dict) -> list[tuple[str, str]]:
    """G8.76 (row R331): status reads who may open the runner's folder and the login file in it where this terminal has the
    rights; where it has not, or that could not be read, the line says it did not read them and why, and is never "ok"."""
    runners = data.get("runners") or {}
    if not runners:
        return []
    what = "the runner's folder and the login file in it"
    admin, why = admin_terminal(host)
    person, who_why = person_sid(host) if admin == "yes" else ("", "")
    if admin != "yes" or not person:
        why = ("this terminal has no administrator rights" if admin == "no" else
               f"whether this terminal has administrator rights could not be read ({why})" if admin != "yes" else
               f"the number of your account could not be read ({who_why})")
        return [("warn", f"not read: {what}, as {why}. Status in a terminal with administrator rights reads them")]
    out = []
    for repo, mine in sorted(runners.items()):
        folder, again = mine.get("folder") or windows_places(host, repo)["runner"], f"{C0}uninstall {repo}{C1}, then setup again, puts it in place anew"
        may = windows_may(person, service_sid(mine["unit"]))["runner"]
        kind, words = access_now(host, folder, may)
        if kind != "as set":
            out.append(("warn", f"{repo}: {words}" + (f". {again}" if kind != "unread" else "")))
            continue
        # the runner writes its login anew by itself at times, and such a file is then its own account's (as doctor reads it)
        why = files_access(host, [os.path.join(folder, x) for x in WINDOWS_FILES], may, owners=(SID_ADMINS, SID_SYSTEM, service_sid(mine["unit"])))
        if why:
            out.append(("warn", f"{repo}: {why}" + (f". {again}" if "could not be read" not in why else "")))
        else:
            out.append(("ok", f"{repo}: {what} can be opened by the runner's own account and administrators alone (read now)"))
    return out


def hold_read_on_windows(gh: GitHub, repo: str, mine: dict) -> str:
    """R379: what GitHub's list says now of the hold an uninstall left, never the record alone: its words for doctor."""
    s, r = read_runner(gh, repo, mine["name"])
    labels = listed_labels(r)
    if s != 200 or (r is not None and labels is None):
        return f". GitHub's list of runners was not read ({answer_told(s, gh)}), so whether jobs land here is not known"
    if r is None or labels == [HELD_LABEL]:
        return ", and no job is taken here"
    return (f". GitHub lists {mine['name']} with {', '.join(labels) or 'no label'}, so it is not held"
            + (" and jobs land here" if r.get("status") == "online" else f", and reads it {r.get('status') or 'with no status'}"))


def doctor_on_windows(repo: str | None, host: Host, gh: GitHub, rep: Report) -> int:
    """G8.63: what setup made on Windows, each thing read now, on this computer and on GitHub. It changes nothing, so it runs in
    any terminal; what only an administrator can read is said as not read there. A setup or an uninstall that did not come to its end is
    named with uninstall, which takes away what is there: that is an administrator's step, and the person's own."""
    data = load_state(host)
    here = {**(data.get("setting_up") or {}), **(data.get("runners") or {})}
    here = {r: m for r, m in here.items() if repo in (None, r)}
    if not here:
        if not (data.get("setting_up") or data.get("runners")) and lost_stop(host, rep, data):
            return rep.code()
        rep.ok((f"no runner of ours serves {repo} on this computer" if repo else "no runner of ours on this computer") + ": nothing to check")
        return rep.code()
    broken, not_read = [], []
    tool_unread: list[tuple[str, str, bool]] = []  # the maintainer's ruling 12-15: then the last line names it, never "as setup made it"
    admin, why = admin_terminal(host)
    if admin != "yes":
        rep.warn(("this terminal has no administrator rights" if admin == "no" else f"whether this terminal has administrator rights could not be read ({why})")
                 + ": who may open the runner's folder, its login file and its settings file is not read below. Doctor in a terminal with "
                 "administrator rights reads them too")
        not_read.append("the runner's folder, its login file and its settings file")
    for rp, mine in sorted(here.items()):
        again = f"{C0}uninstall {rp}{C1}, then setup again, puts it in place anew"
        if rp in (data.get("setting_up") or {}) or mine.get("held_for") == "uninstall":
            cut = "setup" if rp in (data.get("setting_up") or {}) else "uninstall"
            jobs = ", and no job is taken here" if cut == "setup" else hold_read_on_windows(gh, rp, mine)
            rep.warn(f"{rp}: the {cut} here did not come to its end{jobs}. {C0}uninstall {rp}{C1}, in a terminal with "
                     "administrator rights, takes away what is still there, read back" + ("; then setup again" if cut == "setup" else ""))
            broken.append(f"{rp} {cut} not at its end")
            continue
        places = {**windows_places(host, rp), **{k: v for k, v in (("runner", mine.get("folder")), ("tool", mine.get("tool"))) if v}}

        def said(what: str, kind: str, words: str, step: str = again) -> None:
            """kind: "ok", "bad" (not as setup made it) or "unread", which is never counted as kept and never as broken."""
            if kind == "ok":
                return rep.ok(f"{rp}: {words}")
            rep.warn(f"{rp}: {words}" + (f". {step}" if kind == "bad" else ""))
            (broken if kind == "bad" else not_read).append(f"{rp} {what}")
        differ, unread = held_on_windows(host, {**data, "runners": {rp: mine}})
        for x in differ:
            said("service or task", "bad", f"not as setup made it: {x}")
        for x in unread:
            said("service or task", "unread", f"could not be read: {x}")
        if not differ and not unread:
            said("", "ok", "the runner's service and the watch's task are as setup made them")
        kind, got = service_read(host, mine["unit"])
        s, r = read_runner(gh, rp, mine["name"])
        now, record = listed_labels(r), mine.get("held_for")  # R382: held is said only where GitHub's list shows it
        held = bool(record) and HELD_LABEL in (now or [])
        ours = f"our record says {'it may be ' if mine.get('hold_unread') else ''}held for {record}" if record else ""
        if kind == "stopped" and held:
            said("", "ok", f"the runner is held and its service is stopped, so no job is taken here; {C0}resume {rp}{C1} lifts that")
        elif kind == "stopped" and record and now is None:  # read stopped; whether by a drain, GitHub's list does not say
            rep.warn(f"{rp}: the service is stopped, so no job is taken here")
        elif kind == "stopped" and record:
            said("service", "bad", "the service is stopped, so no job is taken here", service_afresh(mine))
        elif kind in ("running", "stopped"):
            said("service", "ok" if kind == "running" else "bad", "the service runs" if kind == "running" else f"the service reads {got.get('State')}",
                 service_afresh(mine))
        want = sorted([HELD_LABEL] if held else mine.get("labels") or [])
        if s != 200:
            said("GitHub's side", "unread", f"GitHub's list of runners was not read ({answer_told(s, gh)})" + (f"; {ours}" if ours else ""))
        elif not r:
            said("GitHub's side", "bad", f"GitHub does not list {mine['name']}" + (f"; {ours}" if ours else ""))
        elif now is None:  # R379: an answer without them is not a runner without labels
            said("GitHub's side", "unread", f"GitHub's answer does not say which labels {mine['name']} has" + (f"; {ours}" if ours else ""))
        elif record and not held:
            said("the hold", "bad", f"{ours}, and GitHub lists {mine['name']} with {', '.join(now) or 'no label of ours'}, so it is not held"
                 + (f", and reads it {r.get('status') or 'with no status'}" if r.get("status") != "online" else
                    "" if kind in ("stopped", "gone") else " and jobs land here"),
                 f"{C0}drain {rp}{C1} holds it, and the watch's next pass sets the record right")
        elif sorted(x.get("name") for x in r.get("labels", [])) != want:
            said("labels", "bad", f"GitHub lists {mine['name']} with the labels {', '.join(sorted(str(x.get('name')) for x in r.get('labels', []))) or 'none'}, "
                 f"not {', '.join(want)}", f"{C0}drain {rp}{C1}, then {C0}resume {rp}{C1}, puts ours back" if held else "Set them as they were on GitHub: the repository's Settings, then Actions, then Runners")
        else:
            said("", "ok", f"GitHub lists {mine['name']} {r.get('status')}, with only our labels" + (" for a runner that is held" if held else ""))
        person, why = person_sid(host)
        may = windows_may(person, service_sid(mine["unit"])) if person else {}
        so_far = len(broken) + len(not_read)
        for what in ("root", "tool", "records", "seen") + (("runner",) if admin == "yes" else ()):
            kind, words = access_now(host, places[what], may[what]) if person else ("unread", f"the number of your account could not be read ({why})")
            if kind != "as set":
                said(f"folder {places[what]}", "unread" if kind == "unread" else "bad", words)
            if kind == "unread" and what == "tool":
                tool_unread.append((places[what], words, bool(itself_or_why(places[what])[1])))
        hooks_again = f"{C0}setup {rp}{C1} again, in a terminal with administrator rights, puts this version's there, or says why not"  # R319
        for path, text in hook_texts_windows(places).items():
            try:
                with open(path, "rb") as f:
                    same = f.read() == text
            except FileNotFoundError:
                said("job hooks", "bad", f"the job hook {path} is not there", hooks_again)
                continue
            except OSError as e:
                said("job hooks", "unread", f"the job hook {path} could not be read ({e.strerror or e})")
                continue
            if not same:
                said("job hooks", "bad", f"the job hook {path} is not as this version writes it", hooks_again)
        files = [*(os.path.join(places["tool"], x) for x in TOOL_FILES), *windows_hooks(places).values()]
        seen = [(x, *there_or_why(x)) for x in files] if person else []
        unread = [f"{x} could not be read ({why})" for x, there, why in seen if there is None]
        if unread:  # row R325: a check that cannot be done is said, never skipped
            said("the tool's files", "unread", "who may open the tool's own files could not be checked: " + "; ".join(unread))
        elif person and all(there for _, there, _ in seen):
            why = files_access(host, files, may["tool"])
            if why:
                said("the tool's files", "unread" if "could not be read" in why else "bad", why)
        if len(broken) + len(not_read) == so_far:
            said("", "ok", "who may open this tool's folders is as setup set it, and both job hooks are as this version writes them")
        setting, why = script_setting(host, "pwsh.exe" if host.which("pwsh.exe") else "powershell.exe")
        if setting == "blocked":
            said("script files", "bad", f"script files are blocked here now by {why}, and the runner starts every step of a job as one",
                 "That setting is not this tool's to change")
        elif setting == "unread":
            said("script files", "unread", f"whether Windows lets script files run could not be read ({why})")
        if admin == "yes" and person:
            # the runner writes its login anew by itself at times, and such a file is then its own account's
            why = files_access(host, [os.path.join(places["runner"], x) for x in WINDOWS_FILES], may["runner"],
                               owners=(SID_ADMINS, SID_SYSTEM, service_sid(mine["unit"])))
            said("login file", "ok" if not why else "unread" if "could not be read" in why else "bad",
                 why or "the runner's login file can be opened by the runner's own account and administrators alone")
            try:
                with open(os.path.join(places["runner"], ".env"), encoding="utf-8", newline="") as f:
                    has = [x.rstrip("\r") for x in lines_of(f.read())]
                missing = [x.split("=", 1)[0] for x in settings_lines_windows(places, setting) if x not in has]
                said("settings file", "bad" if missing else "ok", f"the runner's settings file lacks {', '.join(missing)}: "
                     + ("a job can run here without this tool's hooks" if any("HOOK" in x for x in missing) else
                        "Windows stops every step of a job here, because it blocks script files")
                     if missing else "the runner's settings file names both job hooks")
            except (OSError, UnicodeDecodeError) as e:
                said("settings file", "unread", f"the runner's settings file could not be read ({getattr(e, 'strerror', None) or type(e).__name__})")
        free = host.disk_free(places["root"])
        if free is None:
            said("disk", "unread", "free space for the work folders was not read")
        else:
            said("disk", "ok" if free[0] >= DISK_FLOOR else "bad", f"{gb(free[0])} free for the work folders, "
                 + ("over" if free[0] >= DISK_FLOOR else "under") + f" the {gb(DISK_FLOOR)} floor", "The watch holds the runner until there is more; free some space")
        kind, words = copy_version_line(host, rp, os.path.join(places["tool"], "minions.py"))
        if kind == "ok":
            rep.ok(words)
        else:
            rep.warn(words)
            (not_read if "could not be read" in words else broken).append("the watch's copy of the tool")
    parts = list(dict.fromkeys(not_read))
    if broken:
        rep.stop(f"{len(set(broken))} thing(s) not as setup made them: {', '.join(dict.fromkeys(broken))}. Nothing was changed: take the step each line above "
                 "names, then run doctor again" + (f". Not read: {', '.join(parts)}" if parts else ""))
    elif tool_unread:  # row R324: exit 0 as for any read that failed, and the last line says what was not read
        folder, words, itself = tool_unread[0]
        others = [x for x in parts if not x.endswith(f" folder {folder}")]
        step = f"make {folder} a plain folder this account can read again" if itself else "settle what that says"
        rep.warn(f"the tool's own folder was not read: {words}. Nothing was changed. Your next step: {step}, then run "
                 "doctor again" + (f". Not read: {', '.join(others)}" if others else ""))
    else:
        rep.ok(f"everything that was read is as setup made it. Nothing was changed. {C0}status{C1} says when the watch last read GitHub")
        if parts:  # G8.76 (row R331): what was not read is never on the "ok" line
            rep.warn(f"not read: {', '.join(parts)}")
    return rep.code()


def held_on_windows(host: Host, data: dict) -> tuple[list[str], list[str]]:
    """G8.54: as held_now on Linux, what Windows holds of the runner's service and of the watch's own task, read with no
    administrator rights: (what is not as setup made it, what could not be read and why)."""
    differ, unread = [], []
    for repo, mine in sorted((data.get("runners") or {}).items()):
        unit, what = mine["unit"], f"the service of the runner for {repo}"
        kind, got = service_read(host, unit)
        want = {"StartMode": "Auto", "StartName": f"NT SERVICE\\{unit}", "PathName": service_path(mine["folder"], unit)}
        off = [f"{k}={got.get(k)}" for k, v in want.items() if (got.get(k) or "").lower() != v.lower()]
        if kind == "unread":
            unread.append(f"{what} ({got['why']})")
        elif kind == "gone":
            differ.append(f"{what} (it is not there)")
        elif off:
            differ.append(f"{what} ({', '.join(off)})")
        kind, got = task_read(host)
        want = {"Level": "0", "Enabled": "True", "Batteries": "TrueTrue", "Actions": "1",
                "Arguments": task_arguments(os.path.join(mine["tool"], "minions.py"))}
        off = [f"{k}={got.get(k)}" for k in task_wrong(got, want, int((data.get("watch") or {}).get("every_s") or WATCH_EVERY_S))]
        if kind == "unread":
            unread.append(f"the task {TASK_NAME} ({got['why']})")
        elif kind == "gone":
            differ.append(f"the task {TASK_NAME} (it is not there)")
        elif off:
            differ.append(f"the task {TASK_NAME} ({', '.join(off)})")
    return differ, unread


# ------------------------------------------------------------------------------------------------- uninstall on Windows

# What is this tool's in the runner's folder: the archive's own names (kept in a list beside the tool's copy, written before they
# were unpacked), these, and whatever the runner's account owns. Anything else there was put by somebody, and stays.
RUNNER_LIST = "runner-files.txt"
RUNNER_OWN = (".env", *WINDOWS_FILES, "_diag", "_work")
UPDATED = re.compile(r"^(bin|externals)\.\d+\.\d+\.\d+(?=/|$)")  # GitHub's runner renames these two when it updates itself
PROGRAMS_OF = ("$ErrorActionPreference = 'Stop'; foreach ($p in @(Get-CimInstance Win32_Process)) { "
               "$o = $null; try { $o = (Invoke-CimMethod -InputObject $p -MethodName GetOwnerSid -ErrorAction Stop).Sid } catch { }; "
               "if ($o -eq '@SID@') { @DO@'program=' + $p.ProcessId + ' ' + $p.Name } }; 'read=whole'")


def programs_of(host: Host, sid: str, end: bool = False, shell: str = "powershell.exe") -> tuple[list[str] | None, str]:
    """G8.53: the programs that run under the runner's own account, each as "number name"; with `end`, each is ended first, by
    its number, and what is said is what was found then. (None, why) where that could not be read whole."""
    do = "Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue; " if end else ""
    rc, out = host.run([shell, "-NoProfile", "-NonInteractive", "-Command", PROGRAMS_OF.replace("@SID@", sid).replace("@DO@", do)], timeout=120)
    lines = [x.rstrip("\r") for x in lines_of(str(out))]
    if rc != 0 or "read=whole" not in lines:
        return None, powershell_why(rc, out)
    return [x[len("program="):] for x in lines if x.startswith("program=")], ""


def clear_windows_folder(host: Host, top: str, known, owner: str) -> list[str]:
    """G8.53: empties one of setup's folders on Windows and takes it away, but for what somebody else put there: each thing that
    `known` does not name and the runner's account does not own stays where it is, and is said. A link, a junction or a mounted
    disk is never entered: it is taken away as the name it is, or it stays. Nothing of the runner's account runs by then."""
    def ours(path: str, rel: str) -> bool:
        return known(UPDATED.sub(r"\1", rel)) or (bool(owner) and host.owner_of(path) == owner)

    def clear(folder: str, rel: str) -> list[str]:
        kept = []
        try:
            names = sorted(os.listdir(folder))
        except OSError as e:
            return [f"{folder} (not read: {e.strerror or e})"]
        for n in names:
            path, name = os.path.join(folder, n), f"{rel}/{n}" if rel else n
            try:
                st = os.lstat(path)
            except OSError as e:  # row R325: a name that could not be read is kept, and said as not read
                kept.append(f"{path} (not read: {e.strerror or e})")
                continue
            try:
                link = stat.S_ISLNK(st.st_mode) or names_elsewhere(getattr(st, "st_file_attributes", 0), getattr(st, "st_reparse_tag", 0))
                if link:
                    if ours(path, name):
                        (os.rmdir if os.name == "nt" and getattr(st, "st_file_attributes", 0) & 0x10 else os.remove)(path)
                    else:
                        kept.append(path)
                elif stat.S_ISDIR(st.st_mode):
                    more = clear(path, name)
                    kept += more
                    if not more:
                        if ours(path, name):
                            os.rmdir(path)
                        else:
                            kept.append(path)
                elif ours(path, name):
                    if os.name == "nt" and not st.st_mode & stat.S_IWRITE:  # git keeps its files read-only
                        os.chmod(path, stat.S_IWRITE)
                    os.remove(path)
                else:
                    kept.append(path)
            except OSError as e:
                kept.append(f"{path} ({e.strerror or e})")
        return kept
    there, why = there_or_why(top)
    if there is None:  # row R325: never "gone" for what was not read: kept, and named
        return [f"{top} (not read: {why})"]
    if not there:
        return []
    itself, unread = itself_or_why(top)
    if unread:
        return [f"{top} (not read: {unread})"]
    if not itself:
        return [f"{top} (it is a link to another place now)"]
    kept = clear(top, "")
    if not kept:
        try:
            os.rmdir(top)
        except OSError as e:
            return [f"{top} ({e.strerror or e})"]
    return kept


def idle_on_windows(gh: GitHub, host: Host, repo: str, name: str, sid: str, wait_s: float, poll_s: float) -> str:
    """G8.53: "" once no job runs: GitHub says the runner is not busy, or does not list it, and no job program of the runner's
    runs here, both twice in a row; or why that is not so. No job is ever cut."""
    end, quiet = time.monotonic() + wait_s, 0
    while True:
        s, r = read_runner(gh, repo, name)
        runs, why = programs_of(host, sid)
        if s != 200:
            return f"GitHub could not be read for {repo}'s runners ({code_said(s, gh)}). " + github_next(s, repo, gh=gh)
        if runs is None:
            return f"whether a job runs here could not be read ({why}). Run the same command again"
        busy = bool(r and r.get("busy")) or any(x.lower().endswith(" runner.worker.exe") for x in runs)
        quiet = 0 if busy else quiet + 1
        if quiet == 2:
            return ""
        if busy and time.monotonic() >= end:
            return f"a job runs on {name}, and it is not cut. Your next step: wait until it is through, then run the same command again"
        host.sleep(poll_s)


def windows_jobs_record(host: Host, records: str) -> str:
    """G8.53: the jobs' record goes to the person's own before its folder is emptied; "" or why not. The runner's account writes
    there, so the file is opened as the name it is and never through a link."""
    path = os.path.join(records, "jobs.log")
    there, why = there_or_why(path)
    if there is None:  # row R325: the record is not copied, and that is a stop, said with why and with the step
        return (f"the jobs' record {path} could not be read ({why}), so it was not copied for you and nothing of {records} was "
                f"deleted. Your next step: make {records} a plain folder this account can read again, then run the same command again")
    if not there:
        return ""
    try:
        with os.fdopen(open_no_link(path, os.O_RDONLY), "rb") as f:
            text = f.read().decode("utf-8", errors="replace")
        host.keep_in_record("jobs-windows.log", text)
        host.keep_in_record("README.txt", RECORD_README, append=False)
    except OSError as e:
        return f"the jobs' record {path} could not be kept for you ({e.strerror or e})"
    return ""


def uninstall_on_windows(repo: str, host: Host, gh: GitHub, rep: Report, interactive: bool | None = None, wait_s: float = DRAIN_WAIT_S,
                         poll_s: float = 10, everything: bool = False) -> int:
    """G8.53: takes away what setup made on Windows, whole or cut part-way, as the record names it; each thing is read gone before
    the record forgets it, so the same command run again goes on where this one stopped. Nothing from the runner's folder is
    started here: a job may have changed it, and this run has administrator rights."""
    def no(why: str) -> int:
        again = "" if "the same command" in why else ". The same command run again goes on from here"
        words = why.rstrip(".") + (again if began else f". {nothing_changed()}")
        rep.stop(words)
        return rep.code()
    began = False
    data = load_state(host)
    part = "runners" if repo in (data.get("runners") or {}) else "setting_up"
    mine = (data.get(part) or {}).get(repo)
    if not mine:
        rep.ok(f"no runner of ours serves {repo} on this computer: nothing to uninstall")
        return rep.code()
    admin, why = admin_terminal(host)
    if admin != "yes":
        return no("this terminal has no administrator rights, and taking a service away needs them. Your next step: open a terminal with "
                  "administrator rights (right-click Terminal in the Start menu, then Run as administrator) and run the same command there"
                  if admin == "no" else f"whether this terminal has administrator rights could not be read ({why})")
    root, name, folder = mine.get("root") or "", mine["name"], mine["folder"]
    service = service_name(repo, name)
    sid = service_sid(service)
    lines = [f"This takes the runner for {repo} off this computer and off GitHub: it holds new jobs first, waits for one that runs, and cuts none.",
             f"Then the service, its account, the watch's task and what setup and the runner put into {root or folder} go. A file that somebody "
             "else put there stays, and is named.",
             *moved_jobs_lines(repo, everything, data.get("moves") or {}),
             *([own_files_go(host)] if everything else []),
             f"Your record of what this tool did is kept in {host.record_dir()}; deleting it is only ever your own choice."]
    if not persons_own_eyes(host, rep, lines, host.isatty() if interactive is None else interactive, f"{C0}{tool_cmd()} uninstall {'--all' if everything else repo}{C1}"):
        return rep.code()
    began = True
    journal(host, "uninstall", f"{repo} {name}")
    s, listed = read_runner(gh, repo, name)
    if s != 200:
        return no(f"GitHub could not be read for {repo}'s runners ({code_said(s, gh)}). " + github_next(s, repo, gh=gh))
    labels = listed_labels(listed)
    if listed and labels != [HELD_LABEL]:
        journal(host, "hold", f"{repo} {name} for removal")
        # R379: written down before GitHub is asked: a cut here, or an answer not read, leaves "may be held"
        mine.update(held_for="uninstall", held_at=stamp(host.now()), hold_unread=True, **({"labels_before_hold": labels} if labels else {}))
        save_state(host, data)
        why = not_held(gh, host, repo, data, mine, listed["id"])
        if why:
            return no(why)
        rep.ok(f"held: {name} now carries only {HELD_LABEL}, so no new job lands on it; jobs wait on GitHub")
    mine["held_for"] = "uninstall"  # G8.60: never said as a drain's hold where this run stops on its way
    mine.pop("hold_unread", None)  # R379: read held just now, or GitHub lists no such runner
    save_state(host, data)
    why = idle_on_windows(gh, host, repo, name, sid, wait_s, poll_s)
    if why:
        return no(why)
    journal(host, "service", f"{service} away")
    why = service_away(host, folder, service, poll_s=min(poll_s, 2))
    if why:
        return no(why)
    left, why = programs_of(host, sid, end=True)
    for _ in range(5):
        if left == [] or left is None:
            break
        host.sleep(1)
        left, why = programs_of(host, sid)
    if left is None or left:
        return no(f"programs that a job left could not be ended: {', '.join(left)}. Restart this computer first" if left else
                  f"whether a job left programs running could not be read ({why})")
    rep.ok(f"the service {service} is gone, and nothing runs under its account (read back)")
    if listed:
        journal(host, "delete", f"the runner {name} ({listed['id']}) on GitHub")
        ds, _ = gh.api("DELETE", f"repos/{repo}/actions/runners/{listed['id']}")
        sent = copy.copy(gh)  # R377: what the removal's answer was, before the read back's own takes its place
        s, r = read_runner(gh, repo, name)
        if s != 200:
            return no(f"GitHub could not be read back for {repo}'s runners ({code_said(s, gh)}). " + github_next(s, repo, gh=gh))
        if r is not None:
            return no(f"GitHub still lists {name} (the removal's answer: {code_said(ds, sent)}). "
                      + (came_back("GitHub's list", "a removal can take GitHub a moment to show",
                                   f"remove {name} on GitHub yourself (the repository's Settings, Actions, Runners)")
                         if ds in (204, 404) else github_next(ds, repo, gh=sent)))
    rep.ok(f"GitHub lists no runner {name} for {repo} (read now)")
    if mine.get("task"):
        journal(host, "task", f"{TASK_NAME} away")
        why = task_away(host, os.path.join(mine.get("tool") or "", "minions.py"))
        if why:
            return no(why)
        rep.ok(f"the task {TASK_NAME} is gone (read back)")
    if mine.get("log_source"):
        journal(host, "log", f"the name {LOG_SOURCE} out of Windows' Application log")
        kind, why = log_source(host, "take")
        if kind != "gone":
            return no(f"the name {LOG_SOURCE} could not be taken out of Windows' Application log" + (f" ({why})" if why else ""))
    if mine.get("records"):
        why = windows_jobs_record(host, mine["records"])
        if why:
            return no(why)
    kept = []
    if root:
        list_ = os.path.join(mine.get("tool") or root, RUNNER_LIST)
        try:
            with open(list_, encoding="utf-8") as f:
                archive = set(f.read().split("\n")) - {""}
        except FileNotFoundError:  # a setup cut before it unpacked anything
            archive = set()
        except (OSError, ValueError) as e:
            return no(f"the list of the runner's files, {list_}, could not be read ({getattr(e, 'strerror', None) or e}), so none of them was deleted")
        runner = (lambda rel: rel in archive or any(x.startswith(rel + "/") for x in archive) or rel in RUNNER_OWN or rel.startswith("_diag/"))
        rules = (("download", lambda rel: "/" not in rel and bool(re.fullmatch(RUNNER_ARCHIVE, rel))), ("runner", runner),
                 ("records", lambda rel: rel == "jobs.log"), ("seen", lambda rel: rel.startswith(os.path.basename(folder))),
                 ("tool", lambda rel: rel.removesuffix(".new") in (*TOOL_FILES, "job-started.ps1", "job-completed.ps1") or rel == RUNNER_LIST))
        for what, known in rules:
            if mine.get(what):
                journal(host, "delete", mine[what])
                kept += clear_windows_folder(host, mine[what], known, sid if what in ("runner", "records") else "")
        kept += [x for x in clear_windows_folder(host, root, lambda rel: False, "") if not any(k.startswith(x) for k in kept)]
    journal(host, "removed", f"{repo} {name}")
    data = load_state(host)
    data[part].pop(repo, None)
    if not data[part]:
        data.pop(part)
    if not data.get("runners"):
        data.pop("watch", None)
    save_state(host, data)
    if kept:
        shown = "; ".join(kept[:20]) + (f"; and {len(kept) - 20} more" if len(kept) > 20 else "")
        rep.warn(f"left in {root}, as neither setup nor the runner put it there, or it could not be deleted: {shown}. It is yours to look at")
    ask_off_with_the_last(host, rep)
    rep.ok(f"uninstalled: {repo} has no runner on this computer now" + ("" if kept else f", and {root or folder} is gone"))
    return rep.code()


def own_files_go(host: Host) -> str:
    return f"This tool's own files in {host.state_dir()}, its record of what it made here among them, go last."


def uninstall_all_on_windows(host: Host, gh: GitHub, rep: Report, interactive: bool | None = None, wait_s: float = DRAIN_WAIT_S,
                             poll_s: float = 10, delete_record: bool = False) -> int:
    """G8.57: uninstall --all on Windows: the runner here as uninstall takes it, then this tool's own files, the record last of
    all it needs; the journal goes to the person's record first. Where the record names no setup and something of this tool's
    name is here, it stops: that is not touched on a guess."""
    data = load_state(host)
    repos = {**(data.get("setting_up") or {}), **(data.get("runners") or {})}
    if not repos:
        if lost_stop(host, rep, data):
            return rep.code()
        if not persons_own_eyes(host, rep, ["No runner of this tool is on this computer.",
                                            *moved_jobs_lines(None, True, data.get("moves") or {}), own_files_go(host),
                                            f"Your record of what this tool did is kept in {host.record_dir()}; deleting it is only ever your own choice."],
                                host.isatty() if interactive is None else interactive, f"{C0}{tool_cmd()} uninstall --all{C1}"):
            return rep.code()
    for rp in sorted(repos):
        code = uninstall_on_windows(rp, host, gh, rep, interactive, wait_s, poll_s, everything=True)
        data_now = load_state(host)
        if rp in {**(data_now.get("setting_up") or {}), **(data_now.get("runners") or {})}:
            return code
    take_holds_away(host, rep)  # R295: the watch's task is gone, so nothing writes one again
    for rp in sorted(data.get("moves") or {}):  # G8.62: before the record goes, which alone names each line as it was
        put_back(gh, host, rp, load_state(host), rep)
        if rep.stopped:
            rep.stop(f"the jobs of {rp} that move brought here are not put back yet, so this tool's own files stay: its record alone "
                     "names each line as it was. Settle what the line above says, then run the same command again")
            return rep.code()
    journal(host, "delete", f"{host.state_dir()} (the last step)")
    if not keep_journal_record(host, rep):
        return rep.code()
    aside = aside_files(host)
    say_aside(host, rep, aside)
    delete_ours(host.state_dir(), STATE_NAMES)
    lock_free()  # the two lock files can stay for as long as this command itself holds them: let go, then once more
    left = [x for x in delete_ours(host.state_dir(), STATE_NAMES) if x not in (aside or [])]
    if left:
        rep.warn(f"left in {host.state_dir()}, not written by this tool or not to be deleted now: {', '.join(left)}. It is yours to look at")
    elif not aside:
        rep.ok(f"{host.state_dir()} is gone")
    if delete_record:
        delete_record_if_typed(host, rep)
    listed = []
    for rp, mine in sorted(repos.items()):
        s, r = read_runner(gh, rp, mine["name"])
        if s != 200 or r:
            listed.append(rp)
            rep.warn(f"census: our runner on GitHub for {rp}: " + ("still listed" if r else f"not read ({answer_told(s, gh)})"))
        else:
            rep.ok(f"census: our runner on GitHub for {rp}: none")
    there, why = left_on_windows(host)
    (rep.warn if there or why else rep.ok)("census: on this computer, the folder and the task of this tool: "
                                           + ("; ".join(there + ([f"whether {why}"] if why else [])) or "none"))
    gh_login_census(host, rep)
    skill_folder_census(host, kept_skill_from(data), rep)
    if not (listed or there or why or left or rep.stopped):
        rep.ok("this tool is off this computer")
    return rep.code()


LEFT_COUNT = 1000  # R306: what a job left is counted up to here, so a very large folder does not hold the next job


def job_completed_script(folder: str, records: str | None = None, path: str | None = None) -> str:
    """G4.3 and G4.4: ends the locks, empties this job's work folder, and marks a disk under the floor."""
    return f"""#!/bin/bash
# Windstorm Repo Minions, job completed (G4.3, G4.4, G5.7). Written by setup; owned by root.
{path_line(path)}FOLDER={sh_quote([folder])}
STATE="$FOLDER/_minions"
own_folder() {{
  if ! mkdir -p -- "$STATE" 2>/dev/null; then echo "minions: could not make this hook's own folder ($STATE). What it keeps there is not written"
  elif ! chmod 700 -- "$STATE" 2>/dev/null; then echo "minions: could not close this hook's own folder ($STATE) to other users. It may be readable by others"; fi
}}
own_folder
{record_line("end", records or records_dir_of(folder))}if [ -f "$STATE/inhibit.pid" ]; then
  if pid="$(cat "$STATE/inhibit.pid" 2>/dev/null)"; then
    case "$pid" in ''|*[!0-9]*) ;; *) kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || : ;; esac
    rm -f -- "$STATE/inhibit.pid" 2>/dev/null || echo "minions: the file of this job's hold could not be deleted ($STATE/inhibit.pid). It stays"
  elif [ -e "$STATE/inhibit.pid" ]; then
    echo "minions: the hold against sleep could not be read ($STATE/inhibit.pid); it was not ended; a hold ends by itself at the latest {JOB_HOURS_MOST} hours after the job that made it began"
  fi
fi
# R306: what this job left is deleted, and said to be gone only after it was read gone. All of it as the runner's own user.
# the folder $1 by its own path, only when it is inside this runner's _work and is no link itself
real() {{
  case "${{1##*/}}" in ""|.|..) return 1 ;; esac
  [ -d "$1" ] && [ ! -L "$1" ] && top="$(cd -P -- "$FOLDER" 2>/dev/null && pwd -P)" && up="$(cd -P -- "${{1%/*}}" 2>/dev/null && pwd -P)" || return 1
  case "$up/${{1##*/}}" in "$top/_work/"?*) printf '%s\\n' "$up/${{1##*/}}" ;; *) return 1 ;; esac
}}
# the first mount in or at $1: another disk, or a folder from elsewhere, which is nothing of this job's. Three answers: 0 and
# its name; 1 = none, and the table was read to its end; 2 = the table could not be read, is empty or is cut, which is never
# "none". A Mac has no such table: there each of these folders is said NOT emptied, and stays.
mounted() {{
  table="$(cat -- "$MOUNTS" 2>/dev/null && echo end)" && [ "$table" != end ] || return 2
  while read -r id _ _ _ at _; do
    [ "$id$at" != end ] || return 1
    [ -n "$at" ] || return 2
    case "$at" in *\\\\*) at="$(printf '%b' "${{at//\\\\/\\\\0}}")" ;; esac
    case "$at" in "$1"|"$1"/*) printf '%s\\n' "$at"; return 0 ;; esac
  done <<< "$table"
  return 2
}}
# reads $1. 0 = it is empty. Otherwise left says how many are there, counted to {LEFT_COUNT} and no further
gone() {{
  left="$(LC_ALL=C; export LC_ALL; find "$1" -xdev -mindepth 1 -print0 2>/dev/null | tr -dc '\\000' | head -c {LEFT_COUNT} | wc -c; [ "${{PIPESTATUS[0]}}" = 0 ] || echo unread)"
  case "$left" in *unread) read_whole=no; left="${{left%unread}}" ;; *) read_whole=yes ;; esac
  left=$((left)); [ "$left" = 0 ] && [ "$read_whole" = yes ]
}}
# deletes what is in $1, never through a link, never on another disk. Folders this user closed to itself are opened, its
# own only: all that can be reached at once, then one by one on the way down.
empty() {{
  find "$1" -xdev -mindepth 1 -delete 2>/dev/null; gone "$1" && return
  find "$1" -xdev -type d -user "$UID" ! -perm -u=rwx -exec chmod u+rwx {{}} + 2>/dev/null
  find "$1" -xdev -mindepth 1 -delete 2>/dev/null; gone "$1" && return
  find "$1" -xdev -type d -user "$UID" ! -perm -u=rwx -exec chmod u+rwx {{}} ';' 2>/dev/null
  find "$1" -xdev -mindepth 1 -delete 2>/dev/null
}}
# $1 what it is, $2 its folder, $3 the words when it is empty
say_gone() {{
  if gone "$2"; then [ -z "$3" ] || echo "minions: $3"; return; fi
  if [ "$left" = 0 ]; then n="what is still there after this job could not be read"
  else n="at least $left files and folders are still there after this job"; fi
  echo "minions: NOT emptied: $1, $2: $n. The runner's own user did not get all of it deleted, or something of this job still writes there; the next job can meet what is left. On that computer, delete it as its owner or as an administrator"
}}
MOUNTS=/proc/self/mountinfo
ws= ; temp= ; acts=
for what in ws temp acts; do
  case "$what" in
    ws) given="${{GITHUB_WORKSPACE:-}}"; given="${{given%/}}"; name="this job's work folder" ;;
    temp) given="$FOLDER/_work/_temp"; name="this job's temporary folder" ;;
    acts) given="$FOLDER/_work/_actions"; name="the folder of the actions this job fetched" ;;
  esac
  # row R324: one not there is passed by; one that could not be read is said, never passed by. Not there: the nearest
  # name above it that is there can be entered (or it is there itself, and is no folder)
  if [ ! -d "$given" ]; then
    up="$given"; while [ -n "$up" ] && [ ! -e "$up" ] && [ ! -L "$up" ]; do up="${{up%/*}}"; done
    if [ -z "$up" ] || [ "$up" = "$given" ] || (cd -- "$up") 2>/dev/null; then continue; fi
    echo "minions: NOT emptied: $name, $given: it could not be read, so nothing in it was touched"; continue
  fi
  if ! dir="$(real "$given")"; then
    echo "minions: NOT emptied: $name, $given: it is a link, or not inside this runner's own work folder, so nothing in it was touched"; continue
  fi
  on="$(mounted "$dir")" && rc=0 || rc=$?
  case $rc in
    0) echo "minions: NOT emptied: $name, $dir: another disk or folder is mounted there ($on), so nothing in it was touched"; continue ;;
    1) ;;
    *) echo "minions: NOT emptied: $name, $dir: whether a disk or a folder is mounted there could not be read, so nothing in it was touched"; continue ;;
  esac
  # the actions are downloaded before any hook runs, even for a job the start hook refuses (seen)
  [ "$what" = acts ] && gone "$dir" && continue
  empty "$dir" || :  # what stays is read and said below
  case "$what" in ws) ws="$dir" ;; temp) temp="$dir" ;; acts) acts="$dir" ;; esac
done
# read once more a moment later, so that a program of this job that still writes there is met
[ -z "$ws$temp$acts" ] || sleep 1
[ -z "$ws" ] || say_gone "this job's work folder" "$ws" "this job's work folder was emptied"
[ -z "$temp" ] || say_gone "this job's temporary folder" "$temp" ""
[ -z "$acts" ] || say_gone "the folder of the actions this job fetched" "$acts" "the actions this job fetched were deleted"
avail="$(df --output=avail -B1 "$FOLDER" 2>/dev/null | tail -n 1 | tr -d ' ')" || avail=
case "$avail" in
  ''|*[!0-9]*) ;;
  *) if [ "$avail" -lt {DISK_FLOOR} ]; then date -u +%Y-%m-%dT%H:%M:%SZ > "$STATE/disk-low" || :
       echo "minions: less than {DISK_FLOOR // 1024 ** 3} GB free for the work folders: run drain before the disk fills"
     else rm -f "$STATE/disk-low" || :; fi ;;
esac
exit 0
"""


def resolve_programs(host: Host, names) -> tuple[dict, list]:
    """G8.9: each program's full path, found with your PATH; and the ones not found."""
    found, missing = {}, []
    for n in names:
        p = host.which(n)
        if p:
            found[n] = os.path.abspath(p)
        else:
            missing.append(n)
    return found, missing


def path_for(found: dict) -> str:
    """G8.9: the folders of the resolved programs, in your PATH's order, so each name finds the same program again."""
    order = [os.path.abspath(x) for x in os.environ.get("PATH", "").split(os.pathsep) if x]
    dirs = sorted({os.path.dirname(p) for p in found.values()},
                  key=lambda d: (order.index(d) if d in order else len(order), d))
    return ":".join(dirs)


# the two job hooks, and each one's name while a later setup writes it beside the old (R307)
HOOK_FILES = {x: "file" for n in ("job-started.sh", "job-completed.sh") for x in (n, n + ".new")}
# R307: the hooks as versions 0.1.0 to 0.1.6 wrote them, by the sum of their shape (hook_shape): setup puts this
# version's in the place of one of these, or of one whose sum is in the record; never in the place of another text.
# R359: each release's are added when it is tagged; a test reads the newest tag's own hooks and finds them here.
RELEASED_HOOKS = {"565aa1b680f207a5", "8f7c75765e0256ff", "d5b47581124c0c9c", "272002adba5e8707", "a1c7fef8ee8aeecb"}


def hook_shape(text: str, folder: str) -> str:
    """The sum of a job hook's text without what differs from one computer to another: its PATH and its runner's folder."""
    text = re.sub(r"(?m)^export PATH=.*$", "export PATH=", text).replace(folder, "FOLDER")
    return hashlib.sha256(text.replace(os.path.basename(folder), "NAME").encode("utf-8")).hexdigest()[:16]


def hook_texts(host: Host, folder: str, rep: Report) -> dict[str, str] | None:
    """G8.9: the two job hooks' texts for this computer: every program they run is resolved here, outside your home
    folder (the runner user cannot enter it). None when one is not: said."""
    found, missing = resolve_programs(host, HOOK_PROGRAMS)
    home = host.home().rstrip("/") + "/"
    inside = sorted(f"{n} ({p})" for n, p in found.items() if p.startswith(home))
    if inside or [m for m in missing if m != "systemd-inhibit"]:
        rep.stop("the job hooks need these programs where the runner's user can run them, outside your home folder: "
                 + ", ".join(inside + [f"{m} (not found)" for m in missing if m != "systemd-inhibit"])
                 + ". Install them for the whole computer, then run setup again")
        return None
    every_s = int((load_state(host).get("watch") or {}).get("every_s") or WATCH_EVERY_S)
    return {"job-started.sh": job_started_script(folder, path=path_for(found), every_s=every_s),
            "job-completed.sh": job_completed_script(folder, path=path_for(found))}


def hooks_read(host: Host, repo: str, mine: dict) -> tuple[str, str]:
    """R307: the two job hooks on this computer, against this version's. ("ours", ""), ("older", their names), or
    ("other", what was read) where one is not there, could not be read, or is no text of this tool's."""
    folder, d, older = mine.get("folder") or runner_folder(repo), hook_dir(repo), []
    every_s = int((load_state(host).get("watch") or {}).get("every_s") or WATCH_EVERY_S)
    kept = set(RELEASED_HOOKS) | set((mine.get("hook_sums") or {}).values())
    for name, text in (("job-started.sh", job_started_script(folder, path="x", every_s=every_s)),
                       ("job-completed.sh", job_completed_script(folder, path="x"))):
        was, why = host.read_checked(f"{d}/{name}")
        if was is None:
            return "other", (f"{d}/{name} could not be read ({why})" if why else f"{d}/{name} is not there")
        if hook_shape(was, folder) == hook_shape(text, folder):
            continue
        if hook_shape(was, folder) not in kept:
            return "other", f"{d}/{name} is not as this tool wrote it"
        older.append(name)
    return ("older", " and ".join(older)) if older else ("ours", "")


def hooks_line(host: Host, repo: str, mine: dict) -> tuple[str, str]:
    """R307: the same for status and doctor, three answers."""
    kind, what = hooks_read(host, repo, mine)
    if kind == "ours":
        return "ok", f"{repo}: the job hooks here are this version's ({VERSION})"
    if kind == "older":
        return "warn", (f"{repo}: the job hooks here are an older version's ({what}), so what {VERSION} changed in them does "
                        f"not hold here yet: {C0}setup {repo}{C1} puts this version's in their place; a job may be running")
    return "warn", (f"{repo}: whether the job hooks here are this version's is not known: {what}. {C0}setup {repo}{C1} "
                    "puts this version's there, or says why not")


def refresh_hooks(host: Host, repo: str, folder: str, rep: Report) -> bool:
    """R307: on a computer that is set up, the job hooks are files an earlier setup wrote: this version's are put in
    their place. Each is written beside the old one and moved over it in one step, so a job that runs meanwhile meets
    the old one whole or the new one whole. A hook whose text is not one this tool wrote stays, and is said."""
    texts = hook_texts(host, folder, rep)
    if texts is None:
        return False
    d, ours, new = hook_dir(repo), set(RELEASED_HOOKS), []
    ours |= set((((load_state(host).get("runners") or {}).get(repo) or {}).get("hook_sums") or {}).values())
    for name, text in texts.items():
        path = f"{d}/{name}"
        was, why = host.read_checked(path)
        if why:
            rep.stop(f"could not read {path} ({why}), so this version's job hook was not put in its place. Settle what it "
                     "says, then run the same command again")
            return False
        if was == text:
            continue
        if was is not None and hook_shape(was, folder) not in ours:
            aside = f"{path}.kept-{host.now().strftime('%Y%m%dT%H%M%SZ')}"
            rep.stop(f"{path} is not as this tool wrote it, so it was left as it is, and this version's job hook is not in "
                     "its place. Your next step moves it aside under a dated name, yours to read; then run the same "
                     f"command again: {cmd(f'sudo mv -n -T -- {path} {aside}')}")
            return False
        journal(host, "write", path)
        rc, out = root_file(host, path + ".new", text, "0755")
        if rc == 0:
            rc, out = sudo(host, ["mv", "-f", "-T", "--", path + ".new", path])
        if rc != 0 or host.read(path) != text:
            rep.stop(f"could not put this version's job hook in the place of {path}: {tail(out)}. Settle what it says, then "
                     "run the same command again: what was done is read back, never done twice")
            return False
        new.append(name)
    note_setting(host, repo, "hook_sums", {n: hook_shape(t, folder) for n, t in texts.items()})
    if new:
        rep.ok(f"the job hooks are this version's now ({', '.join(new)}): the next job that starts or ends runs them")
    return True


def install_hooks(host: Host, repo: str, folder: str, rep: Report) -> bool:
    """G4.3, G4.4: the two job hooks, root-owned and read-only to the runner; named in the runner's .env."""
    d = hook_dir(repo)
    texts = hook_texts(host, folder, rep)
    if texts is None:
        return False
    journal(host, "write", f"{d}/job-started.sh, {d}/job-completed.sh and their lines in {folder}/.env")
    sudo(host, ["install", "-d", "-o", "root", "-g", "root", "-m", "0755", HOOKS_ROOT, d])
    # G5.7, G5.14: the jobs' records, written by the runner, read by you (no login or key of this tool's in them).
    rc, grp_ = host.run(["id", "-gn"])
    if late(grp_):  # R266: never a group guessed from an id that gave no answer
        rep.stop(late_words("id, asked for your own group (id -gn),", grp_, "so the jobs' records folder was not made")
                 + ". " + settle_first("run setup again"))
        return False
    group = grp_.strip(BLANKS) if rc == 0 and grp_.strip(BLANKS) else host.user()
    sudo(host, ["install", "-d", "-o", "root", "-g", "root", "-m", "0755", RECORDS_ROOT])
    sudo(host, ["install", "-d", "-o", RUNNER_USER, "-g", group, "-m", "2750", records_dir_of(folder)])
    # G5.15: where the watch, as you, writes when it last read the repository private; the runner reads it.
    sudo(host, ["install", "-d", "-o", host.user(), "-g", group, "-m", "0755", SEEN_ROOT])
    for name, text in texts.items():
        rc, out = root_file(host, f"{d}/{name}", text, "0755")
        if rc != 0:
            rep.stop(f"could not write {d}/{name}: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
            return False
    note_setting(host, repo, "hook_sums", {n: hook_shape(t, folder) for n, t in texts.items()})
    env = runner_env_read(host, folder, rep, repo)  # R128: read as the runner user, never followed by root
    if env is False:
        return False
    # R143: the locale every job gets is the tool's (C.UTF-8), never one that came from a person's shell
    keep = [x for x in lines_of(env or "")
            if not x.startswith(("ACTIONS_RUNNER_HOOK_JOB_", "LANG=", "LANGUAGE=", "LC_"))]
    keep = ["LANG=C.UTF-8"] + keep
    keep += [f"ACTIONS_RUNNER_HOOK_JOB_STARTED={d}/job-started.sh", f"ACTIONS_RUNNER_HOOK_JOB_COMPLETED={d}/job-completed.sh"]
    text = "\n".join(keep) + "\n"
    rc, out = as_runner(host, ["tee", f"{folder}/.env"], input=text)
    if rc != 0:
        rep.stop(f"could not name the job hooks in {folder}/.env: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
        return False
    note_setting(host, repo, "env_sum", env_sum(text))  # R209: what this tool left there, by its sum, never its lines
    rc, out = sudo(host, ["stat", "-c", "%a %U", f"{d}/job-started.sh", f"{d}/job-completed.sh"])
    if late(out):  # R266: never "not root's" from a stat that gave no answer
        rep.stop(late_words("stat, asked who owns the job hooks,", out, "so they were not read back") + ". "
                 + settle_first("run setup again"))
        return False
    if rc != 0 or [x.strip(BLANKS) for x in lines_of(out) if x.strip(BLANKS)] != ["755 root", "755 root"]:
        rep.stop(f"the job hooks are not root's and read-only to the runner: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
        return False
    rep.ok("after each job its work folder is emptied of what the runner's own user may delete, and the job's log says "
           "when something stays; during a job this computer does not fall asleep by itself; a sleep you ask for, or the lid, still puts it to sleep (job hooks, owned by root, read back)")
    return True


ENV_MARK = "minions-env:"
# R206: what the runner user finds at the runner's .env, as sh's own tests answer, each with its own mark; the path is
# the script's one argument, never in its text. -L first: a link is never followed.
ENV_SH = (f'if test -L "$1"; then echo "{ENV_MARK} a link"; elif ! test -e "$1"; then echo "{ENV_MARK} not there"; '
          f'elif ! test -f "$1"; then echo "{ENV_MARK} not a file"; elif ! test -r "$1"; then '
          f'echo "{ENV_MARK} not readable"; else echo "{ENV_MARK} readable"; fi')


def runner_env_read(host: Host, folder: str, rep: Report, repo: str = "") -> str | None | bool:
    """R206 (an error is never an absence): the runner's .env, which the runner's env.sh writes and a person may add lines to, and
    which setup writes back whole with the job hooks' lines. Three answers: its text; None, not there (written new);
    False, could not be read: then it is never written over, setup stops before the hooks' lines, naming the file
    and why, with one step. No line of it is printed or logged."""
    path = f"{folder}/.env"
    rc, out = as_runner(host, ["sh", "-c", ENV_SH, "sh", path])
    marks = [x.strip(BLANKS)[len(ENV_MARK):].strip(BLANKS) for x in lines_of(said(out))
             if x.strip(BLANKS).startswith(ENV_MARK)]
    kind = marks[0] if rc == 0 and len(marks) == 1 else None
    if kind == "not there":
        return None
    why = {"a link": "it is a link, which this tool never follows",
           "not a file": "it is not a plain file",
           "not readable": f"the user {RUNNER_USER} cannot read it",
           None: f"whether it is there could not be read ({code_words('sh', rc, out)})"}.get(kind)
    if kind == "readable":
        rc, text = as_runner(host, ["cat", path])
        if rc == 0:
            return text
        why = code_words("cat", rc, text)  # its words are not shown: they could carry a line of the file
    aside = f"{path}.kept-{host.now().strftime('%Y%m%dT%H%M%SZ')}"
    step = (cmd(f"sudo chown -h {RUNNER_USER} {path} && sudo -u {RUNNER_USER} chmod u+rw {path}")
            if kind == "not readable" else cmd(f"sudo -u {RUNNER_USER} mv -n -T -- {path} {aside}"))
    if kind != "not readable":  # R209: the name it is moved to is read again at the folder's removal, as the .env is
        note_setting(host, repo, "env_aside", aside)
    # R221: the same setup again after this stop takes the half-made runner away and starts fresh (R71), and keeps a
    # copy of the file in the person's record (R209); the stop says so, never that the lines stay in the runner's file
    rep.stop(f"could not read {path} ({why}): the runner's own settings file, "
             + ("so it is not written over, and nothing of it was changed. Your next step makes it the runner user's "
                "own and readable to it, its lines unchanged; then run the same setup again: it takes this half-made "
                "runner away and starts fresh, with a new settings file that holds only this tool's lines, and keeps "
                f"a copy of this file in your record ({host.record_dir()}), named there; a line of your own in it is "
                "yours to add to the new runner's file" if kind == "not readable" else
                "where setup adds the job hooks' two lines and keeps every other line as it is, so it is not written "
                "over, and nothing of it was changed. Your next step moves it aside under a dated name, its lines "
                "unchanged and yours to read; setup then writes a new one with only its own lines, so run the same "
                "setup again")
             + f": {step}")
    return False


ENV_MAX = 1024 * 1024  # R209: a runner .env larger than this is not read: it stays where it is, and its folder with it
KEPT_ENV = "kept-env-"  # R209: the name of a runner .env kept in the person's record begins so


def env_sum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def note_setting(host: Host, repo: str, key: str, value: str) -> None:
    """R209: a fact of a runner's setup kept on its own entry (setting up, or set up), read afresh and saved whole."""
    data = load_state(host)
    entry = ((data.get("setting_up") or {}).get(repo) or (data.get("runners") or {}).get(repo))
    if entry is None:
        return
    entry[key] = value
    save_state(host, data)


OLD_ENV_WORDS = re.compile(r"\S+ kept .* as .*/" + KEPT_ENV + r"\S+ \([0-9]+ lines?, naming ")  # R369: up to 0.1.6


def env_count(text: str) -> str:
    """R369: how many lines, and no word of them. What stands before a "=" is no name for sure: the last line of a key
    of several lines can be letters that end in "="."""
    n = sum(1 for x in text.split("\n") if x.strip(BLANKS))
    return f"{n} line{'s' if n != 1 else ''}"


def env_move_step(path: str, folder: str) -> str:
    """R209: the person's own file, where no command of this tool fits: the word is move, never
    remove. With it gone from the folder, the next setup finds nothing there to keep and the folder goes."""
    return (f"moves {path} out of {folder}, by hand, to a place of yours (it is your file: move it, do not delete "
            "it), and the folder then goes without it")


def keep_env(host: Host, repo: str, folder: str, mine: dict, rep: Report) -> list[tuple[str, str]]:
    """R209: no road of this tool deletes a runner's .env that is not shown to be as
    the tool left it. Called only after the runner's stop is read back (no process of it left: stop_runner, in
    remove_one), before anything in its folder is deleted. Read as the runner user, never as root; its kind first:
    only a plain file is read, a link, a folder, a pipe or a device is never opened (it goes or stays as clear_folder
    rules); its size bound before the read. Three answers: its sum is the one setup kept when it wrote it (goes with
    the folder); another sum, no sum on record (a setup cut before it wrote one) or no read: the person's, kept in
    their record (600 from its first byte, a name of its own per event, its sum compared with the original's before
    anything in that folder is deleted). The same for the name R206's step moved it to. Returns, for each file that
    stays, why and the step that ends that stop at setup (R209: each kind its own step; empty: the
    folder may go). No word of it is printed, logged or journaled: its line count only (R369)."""
    stays = []
    for path, sum_ in ((f"{folder}/.env", mine.get("env_sum")), (mine.get("env_aside") or "", None)):
        if not path.startswith(folder + "/"):
            continue
        rc, out = as_runner(host, ["sh", "-c", ENV_SH, "sh", path])
        marks = [x.strip(BLANKS)[len(ENV_MARK):].strip(BLANKS) for x in lines_of(said(out))
                 if x.strip(BLANKS).startswith(ENV_MARK)]
        kind = marks[0] if rc == 0 and len(marks) == 1 else None
        if kind in ("not there", "a link", "not a file"):
            continue  # nothing to read; a link or a folder is never opened, and clear_folder rules on it
        if kind != "readable":
            why = (f"{path} could not be read as {RUNNER_USER} (" + (f"the user {RUNNER_USER} cannot read it" if
                   kind == "not readable" else code_words("sh", rc, out)) + "), so it is not known to be as this tool "
                   "left it")
            stays.append((why, (f"makes it readable to the runner user, its lines unchanged, and setup then keeps it "
                                "for you: "
                                + cmd(f"sudo chown -h {RUNNER_USER} {path} && sudo -u {RUNNER_USER} chmod u+rw {path}"))
                          if kind == "not readable" else env_move_step(path, folder)))
            continue
        rc, size = as_runner(host, ["stat", "-c", "%s", path])
        size = str(size).strip(BLANKS)
        if rc != 0 or not size.isdigit() or int(size) > ENV_MAX:
            stays.append((f"{path} is " + (f"larger than {ENV_MAX} bytes" if size.isdigit() else
                                           "of a size that could not be read") + ", so it is not read",
                          env_move_step(path, folder)))
            continue
        rc, text = as_runner(host, ["cat", path])
        if rc != 0:
            stays.append((f"{path} could not be read as {RUNNER_USER} ({code_words('cat', rc, text)})",
                          env_move_step(path, folder)))
            continue
        got = env_sum(text)
        if sum_ and got == sum_:
            continue  # as this tool left it: it goes with the folder
        kept, why = keep_copy(host, repo, path, text, got)
        if why:
            room = "could not be made" in why
            stays.append((why, f"makes room in {host.record_dir()} (free space on its disk, or make it a folder you "
                               "can write to), and setup then keeps the file for you" if room else
                          env_move_step(path, folder)))
            continue
        said_ = ("its lines are not the ones this tool wrote there" if sum_ else
                 "this tool kept no sum of it (written before setup's own lines, or by R206's step)")
        rep.ok(f"{path} is a settings file of the runner's that is not as this tool left it ({said_}): it is kept as "
               f"yours in {kept} (yours alone, mode 600; {env_count(text)}), never deleted; the folder goes")
        rep.kept_env = [*getattr(rep, "kept_env", []), kept]
        journal(host, "kept", f"{path} as {kept} ({env_count(text)})")
    return stays


def keep_copy(host: Host, repo: str, path: str, text: str, got: str) -> tuple[str, str]:
    """R209: the person's copy, made new (600 from its first byte, never over an earlier one) and read back; its sum
    the original's, read again as the runner user, before anything in that folder is deleted. (path, "") or ("", why)."""
    data = text.encode("utf-8", "surrogateescape")
    base = f"{KEPT_ENV}{re.sub(r'[^A-Za-z0-9_.-]', '_', repo)}-{os.path.basename(path)}-{host.now().strftime('%Y%m%dT%H%M%SZ')}"
    kept = ""
    for n in range(1, 100):
        try:
            host.keep_in_record("README.txt", RECORD_README, append=False)  # R362: beside the copy, what it can hold
            kept = host.keep_private(base + ("" if n == 1 else f"-{n}"), data)
            break
        except FileExistsError:
            continue
        except OSError as e:
            return "", (f"{path} is not as this tool left it, and its copy could not be made in your record "
                        f"({host.record_dir()}: {e.strerror or type(e).__name__}), so it is not deleted")
    if not kept:
        return "", f"{path} is not as this tool left it, and no free name for its copy was found in your record"
    rc, out = as_runner(host, ["sha256sum", path])
    orig = str(out).strip(BLANKS).split(" ")[0] if rc == 0 else ""
    try:
        back = hashlib.sha256(host.read_private(kept)).hexdigest()
    except OSError:
        back = ""
    if not (orig == got == back):
        return "", (f"{path} is not as this tool left it, and its copy in your record ({kept}) does not read back "
                    "the same as the original, so the original is not deleted")
    return kept, ""


def check_disk_floor(free: int | None, rep: Report, what: str) -> bool:
    """G4.3: under DISK_FLOOR free, no runner is started or released to take jobs."""
    if free is None:
        rep.warn("free space for the work folders: not read")
        return True
    if free < DISK_FLOOR:
        rep.stop(f"only {gb(free)} free for the work folders, under the {gb(DISK_FLOOR)} floor: {what}. Free some "
                 "space first")
        return False
    return True


def runner_version(host: Host, folder: str, rep: Report) -> str | None:
    """G4.5: the runner's own self-update stays on (setup never passes --disableupdate); its version is read."""
    rc, out = as_runner(host, [f"{folder}/bin/Runner.Listener", "--version"])
    v = lines_of(out.strip(" \t\n"))[-1].strip(BLANKS) if rc == 0 and out.strip(" \t\n") else None
    if v and re.fullmatch(r"\d+\.\d+\.\d+", v):
        rep.ok(f"runner version {v}; GitHub's own self-update stays on")
        return v
    rep.warn(f"could not read the runner's version ({tail(out) or f'it answered code {rc}'}); GitHub's own self-update "
             "stays on")  # R178: with what it answered
    return None


def read_runner(gh: GitHub, repo: str, name: str) -> tuple[int, dict | None]:
    """GitHub's answer and our runner in it. An error answer is not "not listed": GitHub answered errors while it
    still listed our runner (HTTP 502, seen), and an uninstall that took that for gone left a runner on GitHub."""
    s, d = gh.api("GET", f"repos/{repo}/actions/runners?per_page=100")
    mine = [r for r in ((d or {}).get("runners", []) if s == 200 else []) if r.get("name") == name]
    return s, (mine[0] if mine else None)


def listed_runner(gh: GitHub, repo: str, name: str) -> dict | None:
    """Our runner as GitHub lists it; None when not listed OR not read. Where gone must mean gone: read_runner."""
    return read_runner(gh, repo, name)[1]


def listed_labels(r: dict | None) -> list[str] | None:
    """The labels GitHub lists for a runner, sorted; None when its answer holds no list of them (R379: an answer without
    the list is not a runner without labels, so nothing is read from it)."""
    labels = (r or {}).get("labels")
    if not isinstance(labels, list) or not all(isinstance(x, dict) and isinstance(x.get("name"), str) for x in labels):
        return None
    return sorted(x["name"] for x in labels)


class PidsUnread(Exception):
    """R167 (rule 6): pgrep answered neither its list (exit 0) nor "none" (exit 1); the words say what it answered."""


def pgrep_read(host: Host, argv: list[str]) -> list[str]:
    """R167: pgrep's three answers: exit 0 is the list, exit 1 is none, anything else could not be read (raised)."""
    rc, out = host.run(argv)
    if rc == 0:
        return [x for x in words_of(out) if x.isdigit()]
    if rc == 1:
        return []
    first = last_line(out)
    raise PidsUnread(code_words("pgrep", rc, out, first[:160]))


def runner_pgrep(host: Host, *rest: str) -> list[str]:
    """R172 (rule 30, (i)): the runner user's processes, asked by the user's NUMBER read from getent, so pgrep never
    answers "invalid user name" (seen: exit 2, in English and in German) and its exit 2 means only that it could not
    answer. A user read absent has no process to read: none (R167; userdel refuses a user whose process runs). A user
    not read: could not be read (raised), never none."""
    kind, uid = runner_user_state(host)
    if kind == "absent":
        return []
    if kind == "unread":
        raise PidsUnread(f"the user {RUNNER_USER} could not be read ({uid})")
    return pgrep_read(host, ["pgrep", "-u", uid, *rest])


def runner_pids(host: Host, folder: str, part: str = "Runner.") -> list[int]:
    """Processes of THIS runner (its own folder's programs), by exact PID. Read only; never a broad kill. Raises
    PidsUnread when pgrep could not answer: never taken for "no process"."""
    # R167 (2026-11-24): with no folder the pattern would be "/bin/Runner.", every runner of
    # the runner user's, another repository's too: no process read is ever made without this runner's own folder
    if not folder.startswith(RUNNERS_HOME) or len(folder) <= len(RUNNERS_HOME) or "/.." in folder:
        raise PidsUnread(f"no runner folder is known ({folder!r}), so no process is read for it")
    return [int(x) for x in runner_pgrep(host, "-f", f"{folder}/bin/{part}")]


def pids_or_unread(host: Host, folder: str, part: str = "Runner.") -> list[int] | bool:
    """R167: for a yes/no "does a process of it run?": a read that could not answer is True (it may run), never no."""
    try:
        return runner_pids(host, folder, part)
    except PidsUnread:
        return True


def set_labels(gh: GitHub, repo: str, runner_id, labels: list[str]) -> tuple[int, list[str] | None]:
    """GitHub's status (R231: for the stop to name) and the labels it then lists for the runner, or None."""
    s, d = gh.api("PUT", f"repos/{repo}/actions/runners/{runner_id}/labels", {"labels": labels})
    if s != 200:
        return s, None
    return s, sorted(x.get("name") for x in (d or {}).get("labels", []) if isinstance(x, dict))


def not_held(gh: GitHub, host: Host, repo: str, data: dict, mine: dict, runner_id) -> str:
    """Asks GitHub for the hold label alone on this runner: "" once it is held, or the stop's words. The one place it is
    asked for, on every system. R379: the caller has written the hold down with `hold_unread` before it asks; here the
    mark goes once GitHub is read to have it, and the whole hold goes where GitHub is read not to have taken it."""
    s, got = set_labels(gh, repo, runner_id, [HELD_LABEL])
    if got != [HELD_LABEL]:
        put = copy.copy(gh)  # R377: what this call's answer was, before the read back's own takes its place
        # GitHub can answer an error and still take the change (HTTP 502, seen): what it lists decides.
        bs, back = read_runner(gh, repo, mine["name"])
        if bs != 200 or (back is not None and listed_labels(back) is None):  # R353: neither taken nor not: not read
            return (f"whether GitHub took the hold label ({code_said(s, put)}) could not be read back ({code_said(bs, gh)}), so the "
                    "runner may be held; nothing else was changed. " + github_next(bs, repo, gh=gh))
        if listed_labels(back) != [HELD_LABEL]:
            for k in HOLD_KEYS:  # R379: not held, so never kept as held: the watch's next pass asks again
                mine.pop(k, None)
            save_state(host, data)
            return (f"GitHub did not take the hold label ({code_said(s, put)}): nothing else was changed. "  # R231
                    + github_next(s, repo, gh=put))
        journal(host, "hold read back", f"{repo} {mine['name']}: "
                + (f"GitHub answered HTTP {s}" if s else "GitHub gave no answer that could be read") + ", and lists it held")
    if mine.pop("hold_unread", None):
        save_state(host, data)
    return ""


def stop_runner(host: Host, unit: str, folder: str, rep: Report, drained: bool, repo: str | None = None) -> bool:
    """G4.6, G4.7: the one way the tool stops a runner. Only after a drain; SIGTERM, then read back that no process
    of this runner is left, before anything may start it again. R167: a read that could not answer stops here."""
    try:
        return _stop_runner(host, unit, folder, rep, drained, repo)
    except PidsUnread as e:
        rep.stop(f"whether a process of the runner is left could not be read ({e}): it is not called stopped, and "
                 "nothing will start it again until that reads. " + settle_first())
        return False


STOPPED_WORDS, RUNNING_WORDS = ("inactive", "failed"), ("active", "activating", "deactivating", "reloading")


def _stop_runner(host: Host, unit: str, folder: str, rep: Report, drained: bool, repo: str | None = None) -> bool:
    if not drained:
        rep.stop("the runner is stopped only after a drain (a stop cancels a running job within seconds): run "
                 f"{C0}drain {repo_word(repo)}{C1} first{placed(repo)}")
        return False
    if not unit:  # R96: a setup cut before it recorded the unit; the runner's own file names it
        unit = unit_named_by_runner(host, folder, None)
    if not unit:
        left = runner_pids(host, folder)
        if left:
            rep.stop(f"the runner's service is not known here, and process(es) {', '.join(map(str, left))} of it run: "
                     f"end them ({C0}sudo kill {' '.join(map(str, left))}{C1}), then run the same command again")
            return False
        rep.ok("the runner had no service here (its setup was cut before one was made), and no process of it is left")
        return True
    journal(host, "stop", unit)
    sudo(host, systemctl("stop", unit))  # systemd sends SIGTERM to the runner's processes
    left = runner_pids(host, folder)
    for _ in range(10):
        if not left:
            break
        host.sleep(1)
        left = runner_pids(host, folder)
    for pid in left:  # still there: SIGTERM by exact PID, then read back again
        journal(host, "SIGTERM", str(pid))
        as_runner(host, ["kill", "-TERM", str(pid)])  # R128: as the runner user, who can end only its own
    if left:
        host.sleep(2)
        left = runner_pids(host, folder)
    rc, active = host.run(systemctl("is-active", unit))
    if left:
        pids = " ".join(map(str, left))
        rep.stop(f"the runner did not stop: process(es) {', '.join(map(str, left))} are left; nothing will start "
                 "it again until they are gone. " + came_back("its processes", "they were told to stop and read for "
                                                              "about 12 seconds; most end within a minute",
                                                              f"end them by their PIDs ({C0}sudo kill {pids}{C1}); then run "
                                                              "the same command again"))
        return False
    word = lines_of(active.strip(" \t\n"))[0].strip(BLANKS) if active.strip(" \t\n") else ""
    if word in RUNNING_WORDS:  # R167 (rule 30): "stopped" only from a stopped word, as seen after real stops
        rep.stop(f"the runner's service reads {word} after its stop, though no process of it is left: it is not "
                 "called stopped, and nothing will start it again. " + unit_next(unit, ("running", word), "run the same command again"))
        return False
    if word not in STOPPED_WORDS:
        rep.stop(f"whether the runner's service stopped could not be read ("
                 f"{code_words('systemctl', rc, active, word[:160])}): it is not called stopped. " + settle_first())
        return False
    rep.ok(f"the runner is stopped: the service is {word}, and no process of it is left")
    return True


def start_runner(host: Host, unit: str, folder: str, rep: Report) -> bool:
    """G4.7: started only when no process of this runner is left, so two copies never run."""
    rc, active = host.run(systemctl("is-active", unit))
    if active.strip(BLANKS) == "active":
        return True
    try:
        left = runner_pids(host, folder)
    except PidsUnread as e:  # R167: never started over a read that could not answer, so two copies never run
        rep.stop(f"whether a process of this runner is still there could not be read ({e}): it is not started "
                 "again, so two copies never run. Run the same command again")
        return False
    if left:
        rep.stop(f"process(es) {', '.join(map(str, left))} of this runner are still there while its service is "
                 "not: it is not started again, so two copies never run")
        return False
    journal(host, "start", unit)
    rc, out = sudo(host, systemctl("start", unit))
    if rc != 0:
        rep.stop(f"the runner's service did not start: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
        return False
    rep.ok("the runner's service is started again")
    return True


HOLD_KEYS = ("labels_before_hold", "held_for", "held_at", "hold_unread")  # hold_unread (R379): asked, no answer read yet


def settle_hold(host: Host, repo: str, data: dict, r: dict) -> None:
    """R379: GitHub's own list, just read, decides what the record says of a hold: listed held, a hold asked for and
    not read is one; listed with live labels, the record says none, so this pass can ask for the hold it needs."""
    mine, labels = data["runners"][repo], listed_labels(r)
    if labels is None:
        return
    if mine.get("hold_unread") and labels == [HELD_LABEL]:
        mine.pop("hold_unread")
        journal(host, "hold read back", f"{repo} {mine['name']}: GitHub lists it held, for {mine.get('held_for')}")
    elif mine.get("held_for") and HELD_LABEL not in labels:
        journal(host, "hold not there", f"{repo} {mine['name']}: GitHub lists it with {','.join(labels)}, "
                                        f"so it is no longer called held for {mine['held_for']}")
        for k in HOLD_KEYS:
            mine.pop(k, None)
        end_restart_hold(host, repo, data, "GitHub does not list it as held")
    else:
        return
    save_state(host, data)


def hold_runner(gh: GitHub, host: Host, repo: str, data: dict, rep: Report, why: str = "drain",
                moved: list | None = None) -> dict | None:
    """The hold (Part 7 C3): our runner carries only `minions-held`, so no new job lands on it. Labels kept to lift it.
    R154: `moved` gets the repository only when this call moved the runner from live labels to held."""
    mine = data["runners"][repo]
    s, r = read_runner(gh, repo, mine["name"])
    if s != 200:
        rep.stop(f"GitHub could not be read for {repo}'s runners ({code_said(s, gh)}): nothing was held, nothing else was changed. "
                 + github_next(s, repo, gh=gh) + (moved_lines_words(data, repo) if why == "removal" else ""))  # R313
        return None
    if r is None:
        rep.stop(f"GitHub does not list our runner {mine['name']} for {repo}: nothing to hold. {C0}status {repo}{C1} "
                 "says what GitHub and this computer read now")
        return None
    labels = sorted(x.get("name") for x in r.get("labels", []))
    if labels != [HELD_LABEL]:
        journal(host, "hold", f"{repo} {mine['name']} for {why} (labels were {','.join(labels)})")
        mine["labels_before_hold"] = labels
        mine["held_for"] = why
        mine["held_at"] = host.now().strftime("%Y-%m-%dT%H:%M:%SZ")
        mine["hold_unread"] = True  # R379: held only once GitHub is read to have it; a cut here leaves "may be held"
        save_state(host, data)
        unheld = not_held(gh, host, repo, data, mine, r["id"])
        if unheld:
            rep.stop(unheld)
            return None
    if mine.pop("hold_unread", None):  # R379: GitHub is read to have it
        save_state(host, data)
    if why in ("drain", "removal") and mine.get("held_for") in (DISK_HOLD, BATTERY_HOLD):
        mine["held_for"] = why  # R379: asked for by name, so neither free space nor mains power lifts it by itself
        save_state(host, data)
    if labels != [HELD_LABEL]:
        if moved is not None:
            moved.append(repo)
    elif moved is not None and mine.get("held_for") == why:
        moved.append(repo)  # held by this same road earlier (a `drain --restart` that had to wait), so still its own
    elif moved is not None:  # R154: already held before this call (read from GitHub's labels now); said as it is
        rep.ok(f"{mine['name']} for {repo} was already held (for {mine.get('held_for') or 'a hold this tool did not write down'}), "
               "read from GitHub now: it stays held after the restart; "
               f"{C0}resume {repo}{C1} lifts it")
        return r
    rep.ok(f"held: {mine['name']} now carries only {HELD_LABEL}, so no new job lands on it; jobs wait on GitHub")
    return r


def job_programs(host: Host, mine: dict) -> list[int]:
    """The job processes of our runner here, by their numbers; PidsUnread where that was not read. On Windows with no
    administrator rights, so a drain needs none (G8.60)."""
    if not mine.get("windows"):
        return runner_pids(host, mine["folder"], "Runner.Worker")
    worker, _, why = windows_side(host, mine)[1:]
    if worker is None:
        raise PidsUnread(why)
    return worker


def wait_idle(gh: GitHub, host: Host, repo: str, mine: dict, wait_s: int, poll_s: float, rep: Report,
              next_cmd: str, lines: str = "") -> str:
    """G5.2, G5.6: wait until both sides say idle, with a deadline said in the line (G8.6). Returns "idle",
    "offline" (no job process here and GitHub says offline) or "running" (the deadline passed: a `waiting` line; or,
    R353, GitHub's list not read: said so, with `lines`, uninstall's own words for the jobs move brought here)."""
    deadline = host.now() + dt.timedelta(seconds=wait_s)
    said = False
    key = ("idle", repo, next_cmd)
    if key in _ASKED["answers"]:
        outside_hold(key, None)  # R208 (k): the round after the wait; what follows is read afresh, under the lock
    let_go = False
    blind = 0  # R353: GitHub's list not read, times in a row
    while True:
        s, r = read_runner(gh, repo, mine["name"])
        r, blind = r or {}, 0 if s == 200 else blind + 1
        if gh.limited():  # G8.14: never poll into a spent limit
            rep.wait(f"for GitHub: {gh.why}. Held, nothing stopped. Next: {C0}{next_cmd}{C1} again after that time")
            return "running"
        busy = bool(r.get("busy"))
        try:
            worker = job_programs(host, mine)
        except PidsUnread as e:  # R167: never "no job runs" from a read that could not answer
            rep.wait(f"whether a job process runs here could not be read ({e}). Held, nothing stopped. "
                     + settle_first(f"{C0}{next_cmd}{C1} again"))
            return "running"
        if blind and not worker:  # R353: never "offline" or "idle" from a list that was not read: asked three times
            if s == 404:  # an answer, the same one when asked again: this login is not shown the repository's runners
                rep.stop(f"GitHub does not show this login {repo}'s runners (HTTP 404), so whether a job runs on "
                         f"{mine['name']} is not known. Held, nothing stopped. " + github_next(s, repo, gh=gh) + lines)
                return "running"
            if blind < 3:
                host.sleep(poll_s)
                continue
            rep.wait(f"whether a job runs on {mine['name']} could not be read from GitHub (asked three times: "
                     f"{answer_told(s, gh)}). Held, nothing stopped. Next: {C0}{next_cmd}{C1} again" + lines)
            return "running"
        if not busy and not worker:
            if let_go:  # R208 (k): the wait ran with the lock let go; the command runs again from its first line
                _ASKED["answers"][key] = "idle"
                _ASKED["last"] = key
                raise AskedOutside()
            return "idle" if r.get("status") == "online" else "offline"
        if host.now() >= deadline:
            side = ", ".join(x for x in (("GitHub says busy" if busy else ""),
                                         (f"a job process runs here ({worker[0]})" if worker else "")) if x)
            rep.wait(f"for the running job to end ({side}); held, nothing stopped. Next: {C0}{next_cmd}{C1} again once the job "
                     "has ended (its run's page on GitHub shows it); a job ends by itself, at the latest at its own "
                     "timeout (360 minutes unless the workflow sets another)")
            return "running"
        if not said:
            rep.ok(f"a job is running ({'GitHub says busy' if busy else 'a job process runs here'}): waiting for it "
                   f"to end, until {deadline.strftime('%H:%MZ')} at the latest; this tool's record is let go while it "
                   "waits, so its watch goes on, and it is read afresh after")
            said = True
        if lock_mine():  # R208 (o): no long wait inside the hold either
            lock_free()
            let_go = True
        host.sleep(poll_s)


@record_guard
def drain(repo: str | None, stop: bool = False, wait_s: int = DRAIN_WAIT_S, poll_s: float = 10,
          host: Host | None = None, gh: GitHub | None = None, out=None, restart: bool = False,
          interactive: bool | None = None) -> int:
    """G4.6, G5.6: hold by label, then wait until both sides say idle, with a deadline (G8.6); `--stop` stops the
    service only after that. G5.11: `--restart` does it for every runner here and says when a restart is safe."""
    host = host or Host()
    gh = gh or GitHub(host)
    rep = Report(out)
    data = load_state(host)
    runners = data.get("runners") or {}
    if restart:
        repos = sorted(runners)
        if repo:
            repos = [repo] if repo in runners else []
    else:
        repos = [repo] if repo in runners else []
    if not repos:
        if lost_stop(host, rep, data):  # R210: never sent to setup over what carries this tool's names
            return rep.code()
        rep.stop(f"no runner of ours serves {repo} on this computer: {C0}setup {repo}{C1} sets one up" if repo else
                 f"no runner of ours on this computer: {C0}look {PLACEHOLDER}{C1}, then {C0}setup {PLACEHOLDER}{C1}, sets one up, "
                 f"{PLACE_WORDS}")
        return rep.code()
    states = {}
    moved: list = []
    for rp in repos:
        got = hold_runner(gh, host, rp, data, rep, "a restart" if restart else "drain", moved if restart else None)
        if restart:  # R380: a hold that could not be read back may be there, so a restart lifts it too
            ours = keep_restart_hold(host, data, moved + ([rp] if got is None and runners[rp].get("hold_unread") else []))
        if got is None:
            if restart and ours:  # R380: what is held already is named, with both ways it ends
                rep.warn(f"held for a restart already: {', '.join(ours)}. That hold {hold_lift_words(host, ours)}. If you do "
                         "not restart now: " + " and ".join(f"{C0}resume {x}{C1}" for x in ours))
            return rep.code()
        if not restart:  # R154: held by name now, so a restart must not lift it, and the hold is said as a drain
            end_restart_hold(host, rp, data, "held by drain by name")
            if runners[rp].get("held_for") == "a restart":
                runners[rp]["held_for"] = "drain"
            save_state(host, data)
    for rp in repos:
        mine = runners[rp]
        nxt = "drain --restart" if restart else f"drain {rp}"
        states[rp] = wait_idle(gh, host, rp, mine, wait_s, poll_s, rep, nxt)
        if states[rp] == "running":
            return rep.code()
        if states[rp] == "idle":
            rep.ok(f"drained: online and idle: {mine['name']} is held, GitHub says online and not busy, and no job "
                   "process runs here")
        else:
            rep.warn(f"drained: no job process runs here, but GitHub says {mine['name']} is offline, so nothing can "
                     "be running on it")
    if restart:
        ours = keep_restart_hold(host, data, moved)
        if ours:
            journal(host, "restart hold", ",".join(ours))
            lift = hold_lift_words(host, ours)  # R153: from the watch's timer read now
            (rep.ok if lift.startswith("lifts by itself") else rep.warn)(
                "online and idle: safe to restart now. The hold on " + ", ".join(ours) + " " + lift)
        else:
            rep.ok("online and idle: safe to restart now. Every runner here was already held before this, and stays "
                   "held after the restart until you resume it")
        return rep.code()
    if stop and runners[repo].get("windows"):  # G8.60: this command has no administrator rights there, and asks for none
        rep.need(f"in PowerShell with administrator rights: {C0}Stop-Service {runners[repo]['unit']}{C1} stops the runner's service, now "
                 f"that no job runs. It starts again with this computer; {C0}resume {repo}{C1} says the step that starts it sooner")
        return rep.code()
    if stop:
        # R73: stopping the service is an admin step: the password is asked here, once, never assumed.
        if not ask_admin_once(host, rep, host.isatty() if interactive is None else interactive,
                              f"{C0}drain {repo} --stop{C1}"):
            return rep.code()
        if not stop_runner(host, runners[repo]["unit"], runners[repo]["folder"], rep, drained=True, repo=repo):
            return rep.code()
    rep.ok(f"{C0}resume {repo}{C1} lets jobs land here again")
    return rep.code()


@record_guard
def resume(repo: str, host: Host | None = None, gh: GitHub | None = None, out=None,
           private_again: bool = False, on_battery: str | None = None, interactive: bool | None = None) -> int:
    """G4.6's other half: lift the hold (and start the service if a drain stopped it), never under the disk floor.
    G5.4: a runner stopped because its repository was no longer private resumes only once the repository is
    private again AND the person says so (`--private-again`)."""
    host = host or Host()
    gh = gh or GitHub(host)
    rep = Report(out)
    asked: list[bool] = []

    def admin() -> bool:
        """R73: starting or enabling the service is an admin step: the password is asked here, once, never assumed."""
        if not asked:
            if not ask_admin_once(host, rep, host.isatty() if interactive is None else interactive, f"{C0}resume {repo}{C1}"):
                return False
            asked.append(True)
        return True
    data = load_state(host)
    mine = (data.get("runners") or {}).get(repo)
    if not mine:
        if lost_stop(host, rep, data):  # R210
            return rep.code()
        rep.stop(f"no runner of ours serves {repo} on this computer: {C0}setup {repo}{C1} sets one up")
        return rep.code()
    windows = bool(mine.get("windows"))
    if windows and (mine.get("public_stop") or mine.get("gone_on_github")):  # G8.60: there setup registers anew after an uninstall
        if mine.get("public_stop"):
            rep.stop(public_words(repo, mine["public_stop"], True))
        else:
            rep.stop(gone_words(repo, mine))
        return rep.code()
    if mine.get("public_stop"):
        if not private_again:
            rep.stop(f"{repo} was not private at {mine['public_stop']['time']}, so the job hook here refuses its jobs "
                     f"{HOOK_CAVEAT}. "
                     f"Once you have made it private again: {C0}resume {repo} --private-again{C1}")
            return rep.code()
        s, d = gh.api("GET", f"repos/{repo}")
        private = d.get("private") if s == 200 and isinstance(d, dict) else None
        if private is not True:  # R230: read not private, or not read: two answers, each with its own step
            read = "could not be read" if s != 200 else "is not said in its answer"
            rep.stop((f"GitHub says {repo} is not private" if private is False else
                      f"whether {repo} is private {read} ({code_said(s, gh)})")
                     + f": the job hook here keeps refusing its jobs {HOOK_CAVEAT}. "
                     + ("Make it private on GitHub, then run the same command again" if private is False else
                        github_next(s, repo, gh=gh)))
            return rep.code()
        rep.ok(f"GitHub says {repo} is private again, and you said so")
        write_seen(host, mine, str(int(host.now().timestamp())))  # G5.15: just read private
        if mine["public_stop"].get("removed"):  # G5.4: coming back is registering again, the person's step
            mine.pop("public_stop", None)
            mine["gone_on_github"] = stamp(host.now())
            save_state(host, data)
            rep.need(f"run {C0}setup {repo}{C1}: it registers the runner again in place, with its folders and labels "
                     "(it asks for this computer's admin password once; this step is yours)")
            return rep.code()
        if not admin():
            return rep.code()
        journal(host, "enable", mine["unit"])
        rc, out = sudo(host, systemctl("enable", mine["unit"]))
        if rc != 0:  # R167: its exit is read; a service not enabled would not come back after a restart
            rep.stop(f"the runner's service could not be enabled again: {tail(out) or f'code {rc}'}. Settle what it "
                     f"says, then {C0}resume {repo} --private-again{C1} again")
            return rep.code()
    if mine.get("gone_on_github"):
        rep.stop(f"GitHub no longer lists our runner {mine['name']}: run {C0}setup {repo}{C1} again to register it")
        return rep.code()
    free = host.disk_free(mine["folder"]) or host.disk_free(host.home())
    if not check_disk_floor(free[0] if free else None, rep, "this command lifts no hold now"):
        return rep.code()
    if on_battery is not None:  # G11.2: the person's word, by name, kept until they change it
        mine["jobs_on_battery"] = on_battery == "too"
        save_state(host, data)
        rep.ok(f"jobs land here on battery too, by your word; {C0}resume {repo} --on-battery-held{C1} undoes it"
               if on_battery == "too" else "on battery the runner is held again, the default")
    kind, got = service_read(host, mine["unit"]) if windows else ("", {})
    active = (kind == "running" if windows else
              host.run(systemctl("is-active", mine["unit"]))[1].strip(BLANKS) == "active")
    if power_source(host) == "battery" and not mine.get("jobs_on_battery"):
        # R381: "lifts by itself" only where the watch will do it: it runs, it reads our runner online (so its service
        # runs), and the hold is the battery's. This word ends any other hold, so the battery takes it over, but never
        # the one of a repository that was not private: the person's word for that is still needed on mains power.
        public = mine.get("public_stop") or mine.get("held_for") == PUBLIC_HOLD
        by_itself = mine.get("held_for") and not public and active and watch_timer_now(host)[0] == "yes"
        if by_itself and mine["held_for"] != BATTERY_HOLD:
            mine["held_for"] = BATTERY_HOLD
            end_restart_hold(host, repo, data, "resumed by your word on battery: the battery holds it now")
            save_state(host, data)
        rep.stop("this computer runs on battery, so this command lifts no hold now (the default for a laptop): plug it in"
                 + (" and the hold lifts by itself" if by_itself else ", then run the same command again")
                 + f", or {C0}resume {repo}{' --private-again' if private_again else ''} --on-battery-too{C1} to take jobs "
                   "on battery")
        return rep.code()
    if windows:
        if kind == "unread":
            rep.stop(f"whether the runner's service runs could not be read ({got['why']}): the runner stays held. "
                     + settle_first(f"{C0}resume {repo}{C1} again"))
        elif kind == "gone":
            rep.stop(f"Windows has no service {mine['unit']}: the runner stays held. Your next step: {C0}uninstall {repo}{C1}, then setup again")
        elif got.get("State") != "Running":
            rep.need(f"the runner's service does not run, so the runner stays held. {service_afresh(mine)}; then {C0}resume {repo}{C1} again")
        else:
            rep.ok(f"the service {mine['unit']} runs, as Windows reads it now")
        if got.get("State") != "Running":
            return rep.code()
    elif not active and not admin():
        return rep.code()
    elif not start_runner(host, mine["unit"], mine["folder"], rep):
        return rep.code()
    if not lift_hold(gh, host, repo, data, rep):
        return rep.code()
    mine.pop("public_stop", None)
    end_restart_hold(host, repo, data, "resumed by your word before a restart")
    save_state(host, data)
    return rep.code()


def keep_restart_hold(host: Host, data: dict, moved: list) -> list[str]:
    """R154: the repositories a restart lifts: only what this road held; a hold set before it stays the person's.
    R380: written as each runner is held, so a stop, a wait or a cut after it never leaves a hold no restart ends."""
    ours = sorted((set(moved) | set((data.get("restart_hold") or {}).get("repos") or [])) & set(data["runners"]))
    if ours:
        data["restart_hold"] = {"time": host.now().strftime("%Y-%m-%dT%H:%M:%SZ"), "boot_id": boot_id(host), "repos": ours}
    else:
        data.pop("restart_hold", None)
    save_state(host, data)
    return ours


def end_restart_hold(host: Host, repo: str, data: dict, why: str) -> None:
    """R154: a restart hold kept for a repository ends when the person resumes it or holds it again by name, so a
    later restart never lifts a hold the person set (or keeps saying a hold that `resume` already lifted)."""
    rh = data.get("restart_hold")
    if not rh or repo not in (rh.get("repos") or []):
        return
    rh["repos"] = [r for r in rh["repos"] if r != repo]
    if not rh["repos"]:
        data.pop("restart_hold", None)
    journal(host, "restart hold ended", f"{repo}: {why}")


def lift_hold(gh: GitHub, host: Host, repo: str, data: dict, rep: Report, tries: int = 9) -> bool:
    """Our labels back, once GitHub lists the runner online."""
    mine = data["runners"][repo]
    want = sorted(mine.get("labels_before_hold") or mine.get("labels") or [])
    r, s = None, 0
    for i in range(tries):
        s, r = read_runner(gh, repo, mine["name"])
        if r and r.get("status") == "online":
            break
        if i == 0 and tries > 1:  # G8.6: the deadline is said once the command really waits
            rep.ok(f"waiting for GitHub to read {mine['name']} online, until "
                   f"{(host.now() + dt.timedelta(seconds=5 * (tries - 1))).strftime('%H:%M:%SZ')} at the latest")
        if i < tries - 1:
            host.sleep(5)
    if not r and s != 200:  # R353
        rep.stop(f"whether GitHub lists our runner {mine['name']} for {repo} could not be read ({code_said(s, gh)}), so no hold was "
                 "lifted, and whether the runner is held now is not known. " + github_next(s, repo, gh=gh))
        return False
    if not r:
        rep.stop(f"GitHub does not list our runner {mine['name']} for {repo}: {C0}status {repo}{C1} says why and what to do")
        return False
    if r.get("status") != "online":
        rep.wait(f"for GitHub to read {mine['name']} online before the hold is lifted. Next: {C0}resume {repo}{C1} again")
        return False
    journal(host, "resume", f"{repo} {mine['name']} labels {','.join(want)}")
    if mine.get("held_for"):
        mine["hold_unread"] = True  # R381: from here on "may be held", until GitHub is read: a cut here leaves that
        save_state(host, data)
    ls, got = set_labels(gh, repo, r["id"], want)
    if got != want:  # R381: GitHub can answer an error and still take the change, as with a hold: what it lists decides
        put = copy.copy(gh)  # R377: what this call's answer was, before the read back's own takes its place
        bs, back = read_runner(gh, repo, mine["name"])
        now = listed_labels(back)
        if bs != 200 or (back is not None and now is None):
            rep.stop(f"whether GitHub took our labels back ({code_said(ls, put)}) could not be read "
                     f"({code_said(bs, gh)}), so the runner may be held or free; nothing else was changed. " + github_next(bs, repo, gh=gh))
            return False
        if now != want:
            settle_hold(host, repo, data, back or {})
            rep.stop(f"GitHub did not take our labels back ({code_said(ls, put)}): "  # R231
                     + ("the runner is still held. " if now == [HELD_LABEL] else
                        f"it no longer lists {mine['name']}. " if back is None else
                        f"it lists {mine['name']} with {', '.join(now) or 'no label'}. ") + github_next(ls, repo, gh=put))
            return False
        journal(host, "resume read back", f"{repo} {mine['name']}: GitHub answered an error, and lists it with our labels")
    for k in HOLD_KEYS:
        mine.pop(k, None)
    save_state(host, data)
    rep.ok(f"resumed: {mine['name']} carries {', '.join(want)} again, so jobs land here")
    return True


# ------------------------------------------------------------------------------------------------ G5 watch and hold

WATCH_EVERY_S = 300  # G5.3: the watch's default interval
WATCH_PASS_S = 240  # R208 (o): a pass ends within this (systemd ends it), so no pass holds the lock past one interval
WATCH_UNIT = "minions-watch"
TOOL_COPY = f"{HOOKS_ROOT}/minions.py"  # the copy the watch runs: root's, so neither the runner nor a job can change it


def tool_copy(data: dict) -> str:
    """G8.54: the copy of the tool the watch runs: on Windows in the folder setup made, which the record names."""
    return next((os.path.join(m["tool"], "minions.py") for m in (data.get("runners") or {}).values() if m.get("windows")), TOOL_COPY)


HOLD_COPY = f"{HOOKS_ROOT}/hold.py"  # R295: the family's writer of hold files, beside the copy that loads it
WATCH_START = f"/usr/bin/python3 -I {TOOL_COPY} watch"  # R147, R190: the watch's start line, its words as written
GAVE_UP_S = 84600  # R340: 23 h 30 min: a job that waited this long and got no runner was given up by GitHub (24 h)
WAIT_WARN_S = 1800  # G5.13: a job waiting longer than this behind our hold is a `warn`, first
GITHUB_GIVES_UP_H = 24  # GitHub cancels a job that waited this long for a runner


def stamp(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def hms(t: dt.datetime) -> str:
    return t.strftime("%H:%M:%SZ")


def parse_stamp(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    try:
        return dt.datetime.strptime(s.replace(".000", ""), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def minutes(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


def boot_id(host: Host) -> str:
    return (host.read("/proc/sys/kernel/random/boot_id") or "").strip(BLANKS)


def survey_words(data: dict, repo: str) -> str:
    """G5.1: the minion's OS and architecture from its own survey, never from GitHub's list (`unknown` there)."""
    entry = (data.get("looks") or {}).get(repo) or {}
    s = entry.get("survey") or {}
    os_ = s.get("os") or s.get("system") or "OS not surveyed"
    words = f"{os_} {s.get('machine') or ''}".strip(BLANKS) + " (from this computer's own survey)"
    # R234: the survey's own time, and a later look that stopped before its survey, said beside it
    if s and entry.get("survey_time"):
        words += f", surveyed {entry['survey_time']}"
    if s and entry.get("surveyed") is False:
        words += f"; the last look, {entry.get('time') or 'at a time not recorded'}, stopped before its survey"
    return words


def computer_side(host: Host, mine: dict) -> tuple[str, list[int] | None, dt.datetime, str]:
    """G5.1: the service's word, the job processes (None when the read could not answer, R170, with why), when."""
    if mine.get("windows"):
        return windows_side(host, mine)
    rc, active = host.run(systemctl("is-active", mine["unit"]))
    try:
        worker, why = runner_pids(host, mine["folder"], "Runner.Worker"), ""
    except PidsUnread as e:  # R170 (AN ERROR IS NEVER AN ABSENCE): never "no job process" from a read that could not answer
        worker, why = None, str(e)
    return answer_or_words(active), worker, host.now(), why


def both_sides_words(r: dict | None, gh_at: dt.datetime, active: str, worker: list[int] | None, at: dt.datetime,
                     read: bool = True, worker_why: str = "") -> tuple[str, str]:
    """G5.1, G5.2: one line, both sides with the time each was read; "idle" only when both agree. R160 (rule 6): a
    list that was not read is never "does not list it". R170: job processes that could not be read (worker None)
    are said so, with what pgrep answered, and the word is that this computer's side could not be read."""
    if not read:
        gh_side = f"GitHub not read (at {hms(gh_at)})"
    elif r is None:
        gh_side = f"GitHub does not list it (read {hms(gh_at)})"
    else:
        gh_side = f"GitHub says {r.get('status', 'not read')}, {'busy' if r.get('busy') else 'not busy'} (read {hms(gh_at)})"
    if worker is None:
        here = f"this computer: service {active}, its job processes not read ({worker_why}) (at {hms(at)})"
        return "this computer's side could not be read", f"{gh_side}; {here}"
    here = f"this computer: service {active}, {'a job process runs (' + str(worker[0]) + ')' if worker else 'no job process'} (read {hms(at)})"
    if r is not None and r.get("status") == "online" and not r.get("busy") and not worker and active == "active":
        word = "idle"
    elif r is not None and (r.get("busy") or worker) and active == "active":
        # R84: GitHub showing the runner offline while a job runs here is a disagreement, never plain "busy"
        word = ("busy" if (r.get("busy") and worker and r.get("status") == "online")
                else "the two sides disagree")
    else:
        word = "not ready"
    return word, f"{gh_side}; {here}"


def queued_jobs(gh: GitHub, repo: str) -> tuple[list[dict], str]:
    """The repository's jobs waiting for a runner, with the labels they ask for and when they were made, and "" or
    what was not read (R235: never taken for no job). R237: runs that have not begun and runs under way (a run under
    way can hold a job that waits for our runner), each list and each run's jobs read to the end, within the bound."""
    runs, unread = [], ""
    for state, said in (("queued", "waiting runs"), ("in_progress", "runs under way")):
        s, got, part, why = read_on(gh, f"repos/{repo}/actions/runs?status={state}&per_page=50", "workflow_runs", 50)
        if got is None:
            return [], f"the list of {said} could not be read ({code_said(s, gh)}). " + github_next(s, repo, gh=gh)
        runs += [r for r in got if r.get("id") not in {x.get("id") for x in runs}]
        if part:
            unread = unread or f"{part} {said} were read ({why})"
    out = []
    for run in runs:
        s2, jobs, part, why = read_on(gh, f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100", "jobs", 100)
        if jobs is None:
            unread = unread or jobs_unread(gh, repo, run["id"], s2)
            continue
        if part:
            unread = unread or f"{part} jobs of run {run['id']} were read ({why})"
        for j in jobs:
            if j.get("status") == "queued":
                out.append({"id": j.get("id"), "name": j.get("name"), "workflow": run.get("name") or run.get("path"),
                            "labels": j.get("labels") or [], "created": parse_stamp(j.get("created_at"))})
    return out, unread


def github_starts(gh: GitHub, repo: str) -> list[tuple[str, str]]:
    """R333 (G5.39): whether GitHub starts this repository's jobs at all, read now, each in three answers. GitHub
    Actions for the repository: on (ok), off (a stop: no workflow runs, here or on GitHub), not read (a warn, never
    ok). The last finished run: one GitHub did not start for the account's or repository's sake (startup_failure with
    no job, as a billing lock makes) is a stop with look's next step; one not read, or whose jobs were not read, is a
    warn; any other says nothing here. R346: one that GitHub did not start for its own file's sake is told once
    ("told", a warn that leaves the outcome as it is) and the run before it is read, up to ten; with none of them
    left, whether GitHub starts the jobs is not read."""
    out = []
    s, d = gh.api("GET", f"repos/{repo}/actions/permissions")
    on = d.get("enabled") if s == 200 and isinstance(d, dict) else None
    if on is True:
        out.append(("ok", f"GitHub Actions is turned on for {repo}"))
    elif on is False:
        out.append(("stop", f"GitHub Actions is turned off for {repo}, so no workflow of it runs at all, here or on "
                            "GitHub. Turning it on is yours, on GitHub: the repository's Settings, under Actions, "
                            "General"))
    else:
        out.append(("warn", f"whether GitHub Actions is turned on for {repo} could not be read ("
                            f"{answer_told(s, gh)}), so it is not said to be on"))
    s, d = gh.api("GET", f"repos/{repo}/actions/runs?status=completed&per_page=10")
    runs = d.get("workflow_runs") if s == 200 and isinstance(d, dict) else None
    if not isinstance(runs, list):
        out.append(("warn", f"the last finished run of {repo} could not be read ({answer_told(s, gh)}), so "
                            "whether GitHub starts its jobs is not said"))
        return out
    told = False
    for run in runs:
        when = run.get("created_at") or "a time not read"
        if run.get("conclusion") == "failure" and run.get("path") and run.get("name") == run.get("path"):
            continue  # R346: a file GitHub could not read is named by its path and gets no job (docs/CONTRACTS.md, C4)
        if run.get("conclusion") != "startup_failure":
            return out
        s, jobs, _, _ = jobs_of(gh, repo, run.get("id"))
        if jobs is None:
            out.append(("warn", f"the last finished run of {repo} ({when}) ended startup_failure, and "
                                + jobs_unread(gh, repo, run.get("id"), s)))
            return out
        if jobs:
            return out
        kind, words = unstarted_run(run, repo)
        if kind != "file":
            out.append(("stop" if kind == "stop" else "warn", f"the last finished run of {repo} ({when}): {words}"))
            return out
        if not told:
            out.append(("told", f"the last finished run of {repo} ({when}): {words}"))
        told = True
    if runs:
        out.append(("warn", f"none of the last {len(runs)} finished run(s) of {repo} says whether GitHub starts its jobs: each is of "
                            "a workflow file that GitHub did not start"))
    return out


def given_up(gh: GitHub, repo: str, labels: set, now: dt.datetime) -> tuple[list[str], str]:
    """R340: the jobs for this computer that GitHub cancelled in the last day after they waited 24 hours for a runner,
    each in words, and "" or what was not read. Such a job is in no queue any more, and no runner's record holds it.
    Looked for in every run that ended and was made between three days and 23 and a half hours ago, whatever the run's
    own end: other jobs of it may have failed, and many later runs may have ended since. A run made earlier and run
    again is not looked through."""
    a, b = (stamp(now - dt.timedelta(seconds=x)) for x in (3 * 86400, GAVE_UP_S))
    s, runs, part, why = read_on(gh, f"repos/{repo}/actions/runs?status=completed&created={a}..{b}&per_page=100", "workflow_runs", 100)
    if runs is None:
        return [], f"the runs of {repo} that ended in the last days ({answer_told(s, gh)})"
    said, unread = [], f"the runs of {repo} that ended in the last days ({part} read: {why})" if part else ""
    for run in runs:
        made, done = parse_stamp(run.get("created_at")), parse_stamp(run.get("updated_at"))
        if not made or not done or (done - made).total_seconds() < GAVE_UP_S or (now - done).total_seconds() > 86400:
            continue
        s, jobs, part, why = read_on(gh, f"repos/{repo}/actions/runs/{run.get('id')}/jobs?filter=all&per_page=100", "jobs", 100)
        if jobs is None or part:
            unread = unread or (f"the jobs of run {run.get('id')} of {repo} "
                                + (f"({answer_told(s, gh)})" if jobs is None else f"({part} read: {why})"))
        for j in jobs or []:
            a, b = parse_stamp(j.get("created_at")), parse_stamp(j.get("completed_at"))
            if (j.get("conclusion") == "cancelled" and not j.get("runner_name") and set(j.get("labels") or []) & labels
                    and a and b and (b - a).total_seconds() >= GAVE_UP_S):
                said.append(f"GitHub cancelled job '{j.get('name')}' ({run.get('name') or run.get('path')}) of {repo} at {hms(b)} "
                            f"after it waited {GITHUB_GIVES_UP_H} hours for a runner")
    return said, unread


SERVICE_WORDS = ("active", "reloading", "activating", "deactivating", "inactive", "failed", "maintenance",  # systemd's own
                 "stopped", "not there", "paused", "start pending", "stop pending", "pause pending", "continue pending")  # Windows'


def next_job_lands(repo: str, mine: dict, r: dict | None, held: bool, active: str, worker_why: str) -> tuple[list[str], list[str]]:
    """R340: with no job waiting, whether the next one for this computer could land: why not, and what was not read. A
    runner that is busy, or held by the person, is neither: the hold is said beside the outcome."""
    red, unread = [], []
    lacks = sorted(set(mine.get("labels") or []) - {x.get("name") for x in r.get("labels", [])}) if r is not None and not held else []
    if lacks:
        red.append(f"our runner for {repo} lacks the label{'s' if len(lacks) > 1 else ''} {', '.join(lacks)} on GitHub, so a job that "
                   "asks for it is not sent here")
    if active not in SERVICE_WORDS:
        unread.append(f"whether the runner's service for {repo} runs ({active})")
    elif active != "active":
        red.append(f"the runner's service for {repo} is {active} here")
    if worker_why:
        unread.append(f"the runner's processes for {repo} ({worker_why})")
    return red, unread


def outcome_line(now: dt.datetime, repos: list[str], red: list[str], unread: list[str], waits: list[float],
                 held: list[str], window_s: int) -> tuple[int, str, str]:
    """R340 (G5.43): the one thing this tool is for, in one line, in three answers: RED with each reason, not read
    (never GREEN over a part not read), or GREEN. (exit code, kind, text)"""
    read = f"read {hms(now)}"
    where = repos[0] if len(repos) == 1 else f"{len(repos)} repositories"
    if red:
        return EXIT_RED, "warn", (f"outcome: RED, {read}, for {where}: " + "; ".join(red)
                                  + (". Also not read: " + "; ".join(unread) if unread else ""))
    if unread:
        return EXIT_UNREAD, "warn", (f"outcome: could not be read ({read}) for {where}, so whether each job that asks for this "
                                     "computer is taken is not known. Not read: " + "; ".join(unread))
    return EXIT_OK, "ok", (f"outcome: GREEN, {read}, for {where}: each job that asks for this computer is taken within "
                           f"{minutes(window_s)}, by what GitHub and this computer say now"
                           + (f"; {len(waits)} wait{'s' if len(waits) == 1 else ''} now, "
                              + ("the longest " if len(waits) > 1 else "") + f"for {minutes(max(waits))}" if waits else "")
                           + "".join(f"; {h}" for h in held))


def copy_version_line(host: Host, repo: str | None = None, copy: str | None = None) -> tuple[str, str]:
    """G4.10 (R101): the version of the copy the watch runs, against this tool's own. Three answers (rule 6): the
    same ("ok"), different ("warn", which is older and the one step), or not read ("warn", never "same")."""
    copy = copy or TOOL_COPY
    again = (f"{C0}setup {repo_word(repo)}{C1} again, in a terminal with administrator rights, puts" if copy != TOOL_COPY else  # R319: Windows
             f"{C0}setup {repo_word(repo)}{C1} again puts")
    text = host.read(copy)
    m = re.search(r'^VERSION = "(\d+\.\d+\.\d+)"', text or "", re.M)
    if not m:
        return "warn", (f"the version of the copy the watch runs ({copy}) could not be read"
                        + ("" if text is None else ": it names none") + f"; {again} this "
                        f"version's copy in place{placed(repo)}")
    theirs = m.group(1)
    if theirs == VERSION:
        return "ok", f"the watch runs this version of the tool ({VERSION})"
    older = tuple(int(x) for x in theirs.split(".")) < tuple(int(x) for x in VERSION.split("."))
    return "warn", (f"the watch runs version {theirs} of the tool, and this is {VERSION}: "
                    + (f"the watch runs the older code. {again} this version's copy in place{placed(repo)}"
                       if older else f"this tool is the older one. Run the newer tool, or {C0}setup {repo_word(repo)}{C1} "
                       f"with this one to put its copy back{placed(repo)}"))


PLUGIN_CACHE = "/plugins/cache/"


def plugin_cache_at(path: str) -> int:
    """Where Claude Code's plugin cache folder stands in a path, -1 when it is not in it. Windows writes the same folder
    with its own mark between the names."""
    return path.replace(os.sep, "/").find(PLUGIN_CACHE)


def skill_from(src: str) -> dict:
    """R161 (rule 29 (a), (e)): where the skill that ran setup came from, as setup keeps it. From inside Claude Code's
    plugin cache: the path of Claude Code's own list of plugins and the plugin's name in it, never the version
    folder (an update moves the plugin to a new one and the old one is taken away later). From a clone: its folder."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(src)))
    at = plugin_cache_at(root + os.sep)
    if at >= 0:
        base, rest = root[:at], (root + os.sep)[at + len(PLUGIN_CACHE):]
        parts = [x for x in rest.split(os.sep) if x]
        return {"plugin": f"{parts[1]}@{parts[0]}", "list": os.path.join(base, "plugins", "installed_plugins.json")} \
            if len(parts) >= 2 else {}
    return {"clone": root}


def kept_skill_from(data: dict) -> dict:
    """R161: what setup kept; a record that kept a folder (written before R161) is read the same way."""
    if data.get("skill_from") is not None:
        return data["skill_from"] or {}
    old = data.get("skill_folder")
    return skill_from(os.path.join(old, "scripts", "minions.py")) if old else {}


def plugin_listed(host: Host, path: str, name: str) -> bool | None:
    """R161 (rule 29 (e), rule 6): whether Claude Code's own list names the plugin. False only when the list was read
    and has no key for it. None when the list is not there (a record carried to another computer names a list that
    computer never had) or not as Claude Code was seen to write it: a key with no row, or a row with no installPath."""
    text = host.read(path)
    if text is None:
        return None
    try:
        d = json.loads(text)
    except ValueError:
        return None
    plugins = d.get("plugins") if isinstance(d, dict) else None
    if not isinstance(plugins, dict):
        return None
    if name not in plugins:
        return False  # seen (rule 29 (e), Claude Code 2.1.331): `plugin uninstall` alone takes the key off
    rows = plugins[name]
    # seen: one row per install, with its installPath; a key with no row, or a row with no installPath, was not seen
    if isinstance(rows, list) and rows and all(isinstance(r, dict) and isinstance(r.get("installPath"), str)
                                               and r["installPath"] for r in rows):
        return True
    return None


def skill_folder_line(host: Host, data: dict) -> tuple[str, str] | None:
    """G6.12 (R107, rule 8; R161, rule 29 (e)): the runner is what the person set up, so it goes on after Claude Code's
    own `plugin uninstall`; status says the skill is gone and names the one command that takes the runner off. None
    while it is there. Three answers (rule 6). A plugin is "removed" only when Claude Code's own list was read and
    names it nowhere; a version folder's absence or mark is never read (an update leaves both behind)."""
    src = kept_skill_from(data)
    off = f"{C0}python3 -I {shell_word(tool_copy(data))} uninstall --all{C1}"
    goes_on = ("this runner and its watch go on taking your repository's jobs, as you set them up. The one command "
               f"that takes them off, in your own terminal: {off}")
    if src.get("plugin"):
        named = plugin_listed(host, src["list"], src["plugin"])
        if named is None:
            return "warn", (f"whether the skill {src['plugin']} is still installed in Claude Code could not be read "
                            f"(its own list, {src['list']}, could not be read); if you removed it, {off} takes the "
                            "runner off")
        if named:
            return None
        return "warn", (f"Claude Code's own list of plugins ({src['list']}) names {src['plugin']} nowhere, as after "
                        f"Claude Code's own plugin uninstall: {goes_on}")
    root = src.get("clone")
    if not root:
        return None
    there = host.there(root)
    if there is None:
        return "warn", (f"whether the skill's folder ({root}) is still there could not be read; if you removed the "
                        f"skill, {off} takes the runner off")
    if there:
        return None
    return "warn", f"the skill's folder ({root}) is gone: {goes_on}"


UPDATES_OFF_BY = ("DISABLE_AUTOUPDATER", "DISABLE_UPDATES", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")
UPDATES_FORCED_BY = "FORCE_AUTOUPDATE_PLUGINS"
MANAGED_SETTINGS = "/etc/claude-code"  # the settings a company gives, in one file and a folder of more; Linux
MANAGED_SETTINGS_WIN = "C:\\Program Files\\ClaudeCode"  # R375: the same on Windows, where the registry can hold them too
MANAGED_VALUE_WIN = "SOFTWARE\\Policies\\ClaudeCode, value Settings"
MANAGED_OWN_KEYS = ("wslInheritsWindowsSettings", "managedSourcesBehavior")  # they say how settings are taken, and set nothing
FROM_CLAUDE_AI = "claudeai-"  # the names Claude Code keeps for catalogs of claude.ai: a list of their own, on by default
OFF_BY_DEFAULT = ("github", "git", "url", "file", "directory", "settings")  # the kinds of source a person adds by hand


def json_there(host: Host, path: str, got: tuple | None = None) -> dict | None:
    """Three answers (rule 6): the object; None when the file is not there; ValueError, with why, when it is not read.
    `got`: what a place that is no file answered."""
    text, why = got or host.read_checked(path)
    if why:
        raise ValueError(f"{path} could not be read ({why})")
    if text is None:
        return None
    try:
        d = json.loads(text)
    except ValueError:
        d = None
    if not isinstance(d, dict):
        raise ValueError(f"{path} is not in the form Claude Code writes")
    return d


def part_of(d: dict, key: str, where: str) -> dict:
    """An object inside an object: {} when it is not there; ValueError when it is of another kind."""
    v = d.get(key)
    if v is not None and not isinstance(v, dict):
        raise ValueError(f"\"{key}\" in {where} is not in the form Claude Code writes")
    return v or {}


def switch_set(name: str, value) -> bool:
    """Whether one of Claude Code's own variables is on, by its page on them: 1, true, yes, on against 0, false, no,
    off, in any casing; the traffic one is on at any value but an empty one. Any other value: ValueError, never a guess."""
    word = str(value).strip().lower()
    if name == "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC":
        return str(value) != ""
    if word in ("1", "true", "yes", "on"):
        return True
    if word in ("", "0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} is set to a value that Claude Code's page on its variables does not name")


def persons_settings(host: Host, src: dict) -> str:
    """The person's own settings file of Claude Code, beside the plugins or where CLAUDE_CONFIG_DIR says."""
    return os.path.join(host.environ().get("CLAUDE_CONFIG_DIR") or os.path.dirname(os.path.dirname(src["list"])),
                        "settings.json")


def known_catalogs(src: dict) -> str:
    """Claude Code's own list that names the plugin's catalog."""
    return os.path.join(os.path.dirname(src["list"]), "known_marketplaces_claudeai.json"
                        if src["plugin"].rsplit("@", 1)[1].startswith(FROM_CLAUDE_AI) else "known_marketplaces.json")


def updates_switch(host: Host, src: dict) -> tuple[str, str]:
    """R367 (family rule 83 (c)): whether Claude Code updates this plugin by itself, as its own files here say it now:
    "on", "off" or "unread", and the words. The order is Claude Code's own (its page on how plugins load, read
    2026-12-22): a variable that switches updates off for every catalog, unless the forcing one is set; then
    autoUpdate on the catalog's entry in a settings file, the company's before the person's; then on its entry in the
    list of catalogs; then the default: off for a catalog the person added, on for one of claude.ai, not known for a
    source of another kind. Reads only. A project's own settings are not read: status does not know
    in which project the person works. R373: what a company sends over the network stands above every file; the form of
    Claude Code's copy of it is not on its page, so a copy that can bear on updates makes the answer "unread"."""
    windows = host.system() == "Windows"
    if not windows and host.system() != "Linux":  # R373: a Mac's profile can hold a company's settings
        return "unread", "on this system this tool does not read every place where a company can set that"
    folder, sep = (MANAGED_SETTINGS_WIN, "\\") if windows else (MANAGED_SETTINGS, "/")
    base = f"{folder}{sep}managed-settings"
    catalog = src["plugin"].rsplit("@", 1)[1]
    env = host.environ()
    known = known_catalogs(src)
    try:
        more = host.listdir_or_none(f"{base}.d")
        if more is None:
            raise ValueError(f"{base}.d could not be read")
        # the first that says something counts: the company's files, the last one first, then the person's
        files = [f"{base}.d{sep}{x}" for x in sorted(more, reverse=True)
                 if x.endswith(".json") and not x.startswith(".")]
        files += [f"{base}.json", persons_settings(host, src)]
        settings = [(f, d) for f in files if (d := json_there(host, f)) is not None]
        company = [f for f, _ in settings if f != files[-1]]
        if windows:  # R375: the computer's value stands above the files, and the account's own counts where neither is there
            for hive in ("HKLM", "HKCU"):
                place = f"{hive}\\{MANAGED_VALUE_WIN}"
                if hive == "HKCU" and company:
                    break
                d = json_there(host, place, host.company_value(hive))
                if d is None or not [k for k, v in d.items() if k not in MANAGED_OWN_KEYS and v is not None]:
                    continue
                if company:
                    raise ValueError(f"a company's settings are in two places here, {place} and {company[0]}, and this tool "
                                     "does not read which of them counts for updates")
                settings, company = [(place, d), *settings], [place]
        sent = os.path.join(os.path.dirname(files[-1]), "remote-settings.json")
        text, why = host.read_checked(sent)
        if why:
            raise ValueError(f"{sent} could not be read ({why})")
        if (text or "").strip() not in ("", "{}") and (company or any(
                x in text for x in (catalog, "extraKnownMarketplaces", UPDATES_FORCED_BY, *UPDATES_OFF_BY))):
            raise ValueError(f"{sent} holds settings that a company sends to Claude Code here, and this tool does not read "
                             "what they say on updates")
        given = [(f, part_of(d, "env", f)) for f, d in settings] + [("the environment of this command", env)]

        def switched(name: str) -> str | None:
            where, value = next(((f, e[name]) for f, e in given if name in e), ("", ""))
            return where if switch_set(name, value) else None

        off_by = [(n, w) for n in UPDATES_OFF_BY if (w := switched(n))]
        if off_by and not switched(UPDATES_FORCED_BY):
            return "off", (f"for every catalog, by {' and '.join(f'{n} ({w})' for n, w in off_by)}. While that is set, "
                           "Claude Code hides its own switch too")
        places = [(f, part_of(part_of(d, "extraKnownMarketplaces", f), catalog, f)) for f, d in settings]
        ruled = [(f, e) for f, e in places if e and f in company][:1]  # R373: the last one's entry replaces the others' whole
        places = ruled + [(f, e) for f, e in places if f not in company]
        listed = json_there(host, known) or {}
        entry = part_of(listed, catalog, known)
        for where, e in [*places, (known, entry)]:
            v = e.get("autoUpdate")
            if v is not None and not isinstance(v, bool):
                raise ValueError(f"autoUpdate for {catalog} in {where} is neither true nor false")
            if v is not None:
                return ("on" if v else "off"), f"for the catalog {catalog}, as {where} says"
        if not entry:
            raise ValueError(f"{known} does not name the catalog {catalog}")
        if catalog.startswith(FROM_CLAUDE_AI):
            return "on", f"for the catalog {catalog}: on is where Claude Code starts for one of claude.ai"
        if part_of(entry, "source", known).get("source") not in OFF_BY_DEFAULT:
            raise ValueError(f"{known} names a kind of source for the catalog {catalog} that this tool does not know")
        return "off", f"for the catalog {catalog}: nobody switched them on, and off is where Claude Code starts"
    except ValueError as e:
        return "unread", str(e)


def updates_line(host: Host, data: dict) -> tuple[str, str] | None:
    """R367: status's one line on it. The plugin this very file stands in, else what ran setup, by the record. None
    where Claude Code no longer lists the plugin: skill_folder_line says that."""
    src = skill_from(__file__)
    src = src if src.get("plugin") else kept_skill_from(data)
    if src.get("clone"):
        return "ok", (f"updates of this skill: off, as for every clone ({src['clone']}): nothing updates it by itself. "
                      "A newer release is cloned into a folder of its own")
    if not src.get("plugin"):
        return "warn", ("updates of this skill: whether they are on could not be read: this tool's record does not say "
                        "where the skill came from")
    if plugin_listed(host, src["list"], src["plugin"]) is False:
        return None
    answer, words = updates_switch(host, src)
    if answer == "on":
        return "ok", (f"updates of this skill: on, {words}. Claude Code fetches a new version during a session, and it "
                      "works after /reload-plugins or in the next session")
    step = ("Your one step, in Claude Code: type /plugin, open the Marketplaces tab, choose "
            f"{src['plugin'].rsplit('@', 1)[1]}, choose \"Turn on auto-update\"")
    if answer == "off":
        return "warn", (f"updates of this skill: off, {words}, so this version stays until you update it yourself"
                        + ("" if words.startswith("for every catalog") else f". {step}"))
    return "warn", (f"updates of this skill: whether they are on could not be read: {words}. In Claude Code: type /plugin, open "
                    f"the Marketplaces tab, choose {src['plugin'].rsplit('@', 1)[1]}; the line there says whether its updates are on")


def updates_ask(host: Host, yes: bool) -> list[str]:
    """R368 (family rule 83 (b)): setup's own line on updates, read by the person before anything changes. With the yes
    in words (--updates-on) it says what will be written; without it, where updates are off, how to say yes. A false found
    there is the person's or one that an earlier uninstall left: the two look the same, so both are said."""
    src = skill_from(__file__)
    answer, words = updates_switch(host, src) if src.get("plugin") else ("", "")
    if answer != "off":
        return []
    _, false_there, where = words.removesuffix(" says").partition(", as ")
    if words.startswith("for every catalog") or false_there and where not in (persons_settings(host, src), known_catalogs(src)):
        # as updates_on: the word cannot reach these, a variable or a company's own false
        return [f"Claude Code does not update this skill by itself here: updates are off {words}. Setup leaves that as it "
                "is, and --updates-on does not change it."]
    found = f" (in {where}, by your own choice, or left so by an earlier uninstall)" if false_there else ""
    catalog, path = src["plugin"].rsplit("@", 1)[1], persons_settings(host, src)
    if host.system() == "Windows":  # R375: read there, and not written yet
        return ["Claude Code does not update this skill by itself here: updates are off for the catalog it came from, "
                f"{catalog}{found}. Setup leaves that as it is. If you want them on, in Claude Code: type /plugin, open the "
                f"Marketplaces tab, choose {catalog}, choose \"Turn on auto-update\"."]
    if yes:
        return [f"By your word --updates-on, setup switches on Claude Code's own updates for the catalog {catalog}: it "
                f"writes \"autoUpdate\": true on that catalog's entry in {path}, after a copy of that file. It counts for "
                f"every plugin you have from {catalog}, not this skill alone. {C0}uninstall --all{C1} switches them off again, as before "
                "setup, unless another plugin from it is installed then."]
    return ["Claude Code does not update this skill by itself here: updates are off for the catalog it came from, "
            f"{catalog}{found}. Setup leaves that as it is. If you want them on, press Ctrl-C and give the same command with "
            "--updates-on at its end."]


def persons_json(host: Host, path: str) -> tuple[bytes | None, dict]:
    """R368: (the file's bytes, what it says) for a file that is written back: read strictly, so that nothing in it is
    lost. ValueError, with why, never a value from the file."""
    try:
        raw = host.read_whole(path)
    except OSError as e:
        raise ValueError(f"{path} could not be read ({e.strerror or type(e).__name__})") from None
    if raw is None:
        return None, {}

    def once(pairs):  # a key given twice would lose one of its two values
        if len({k for k, _ in pairs}) != len(pairs):
            raise ValueError
        return dict(pairs)
    try:
        d = json.loads(raw.decode("utf-8"), object_pairs_hook=once)
    except ValueError:
        d = None
    if not isinstance(d, dict):
        raise ValueError(f"{path} is not in the form Claude Code writes")
    return raw, d


def persons_json_out(host: Host, path: str, was: bytes | None, d: dict) -> None:
    """R368: written only over the bytes that were read: Claude Code writes this file too."""
    if host.read_whole(path) != was:
        raise ValueError(f"{path} changed while this tool worked on it")
    text = json.dumps(d, indent=2, ensure_ascii=False) + "\n"
    host.write_persons(path, (text.replace("\n", "\r\n") if b"\r\n" in (was or b"") else text).encode("utf-8"))


def updates_on(host: Host, rep: Report, yes: bool) -> None:
    """R368 (family rule 83 (b)): the last act of a setup that ended well, only on --updates-on. It writes one word on
    this catalog's entry in the person's own settings file; the list of catalogs is Claude Code's and is never written."""
    if not yes:
        return
    src = skill_from(__file__)
    left = "updates of this skill: setup did not switch them on"
    if not src.get("plugin"):
        rep.warn(f"{left}: this copy came from no catalog of Claude Code, so there is nothing to switch on")
        return
    answer, words = updates_switch(host, src)
    if answer == "on":
        rep.ok(f"updates of this skill: on already, {words}; nothing was written")
        return
    catalog, path = src["plugin"].rsplit("@", 1)[1], persons_settings(host, src)
    if answer == "unread" or words.startswith("for every catalog") or MANAGED_SETTINGS in words:
        rep.warn(f"{left}: " + ("whether they are on could not be read: " if answer == "unread" else "they are off ") + words)
        return
    try:
        raw, d = persons_json(host, path)
        extra = part_of(d, "extraKnownMarketplaces", path)
        ours = part_of(extra, catalog, path)
        source = ours.get("source") or part_of(json_there(host, known_catalogs(src)) or {}, catalog,
                                                known_catalogs(src)).get("source")
        if not isinstance(source, dict):
            raise ValueError(f"where the catalog {catalog} comes from is not said in {known_catalogs(src)}")
        if raw is not None:
            copy = os.path.join(host.state_dir(), f"claude-settings-{host.now().strftime('%Y%m%dT%H%M%SZ')}.json")
            with os.fdopen(os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as f:
                f.write(raw)
        data = load_state(host)  # before the write, so that a cut between the two still leaves the way back
        data["updates_on"] = {"file": path, "catalog": catalog, "plugin": src["plugin"], "list": src["list"], "made_file": raw is None,
                              "had_list": "extraKnownMarketplaces" in d, "had_entry": catalog in extra,
                              **({"was": ours["autoUpdate"]} if "autoUpdate" in ours else {})}
        save_state(host, data)
        journal(host, "write", f"autoUpdate true for the catalog {catalog} in {path}")
        d["extraKnownMarketplaces"] = {**extra, catalog: {"source": source, **ours, "autoUpdate": True}}
        persons_json_out(host, path, raw, d)
    except (OSError, ValueError) as e:
        rep.warn(f"{left}: {e if isinstance(e, ValueError) else e.strerror or type(e).__name__}. {path} is as it was. The "
                 f"same switch in Claude Code: type /plugin, open the Marketplaces tab, choose {catalog}, choose "
                 "\"Turn on auto-update\"")
        return
    answer, words = updates_switch(host, src)
    (rep.ok if answer == "on" else rep.warn)(
        f"updates of this skill: {'could not be read back' if answer == 'unread' else answer}, {words}"
        + (f". It counts for every plugin from {catalog}; {C0}uninstall --all{C1} switches them off again, as before "
             "setup, unless another plugin from it is installed then"
           if answer == "on" else ""))


def catalog_neighbours(host: Host, path: str, catalog: str, ours: set) -> list[str] | None:
    """R371: the other plugins from this catalog that Claude Code's own list names as installed, by name; None when that
    list could not be read."""
    try:
        plugins = json.loads(host.read(path) or "").get("plugins")
    except (ValueError, AttributeError):
        return None
    if not isinstance(plugins, dict):
        return None
    return sorted(k.rsplit("@", 1)[0] for k in plugins if k.endswith(f"@{catalog}") and k not in ours)


def updates_back(host: Host, data: dict, rep: Report) -> None:
    """R368: uninstall --all switches the updates that setup switched on off again: what stood in the person's settings
    before comes back (no word, false, or no entry at all), and what the person set since is theirs and stays. Claude Code
    copies setup's true into its own list of catalogs, which this tool never writes, and goes on by that copy when the word
    is gone (seen in 2.1.356, 2026-12-23): where that copy says true and no word stood here before, false is written, which
    its next session copies too. Then the switch is read again and said as read."""
    kept = data.get("updates_on")
    if not kept:
        return
    path, catalog = kept["file"], kept["catalog"]
    by_hand = (f"In Claude Code: type /plugin, open the Marketplaces tab, choose {catalog}; the line there says whether its "
               "updates are on, and switches them")
    from_ = [kept, skill_from(__file__), kept_skill_from(data)]  # a record that does not name the plugin is read too
    names = [x["plugin"] for x in from_ if x.get("plugin")]
    src = {"plugin": next((n for n in names if n.endswith(f"@{catalog}")), f"this@{catalog}"),
           "list": next((x["list"] for x in from_ if x.get("list")), "") or os.path.join(os.path.dirname(path), "plugins", "installed_plugins.json")}
    known, copied = known_catalogs(src), False
    try:
        raw, d = persons_json(host, path)
        extra = part_of(d, "extraKnownMarketplaces", path)
        ours = part_of(extra, catalog, path)
        if ours.get("autoUpdate") is not True:  # theirs now, and left; but the copy may still say true (seen, as above)
            answer, words = updates_switch(host, src)
            left = f"Claude Code's updates for the catalog {catalog}: left as {path} has them now; setup's word is no longer there"
            if answer == "off":
                rep.ok(left)
            elif words == f"{known} does not name the catalog {catalog}":
                rep.ok(f"{left}, and Claude Code no longer lists the catalog")
            else:
                rep.warn(f"{left}. " + (f"They still read on, {words}" if answer == "on" else
                                        f"Whether they are on could not be read: {words}") + f". {by_hand}")
            return
        others = catalog_neighbours(host, src["list"], catalog, set(names))
        if others is None or others:  # R371 (family rule 83 (b)): the switch is the catalog's, not this skill's alone
            rep.warn(f"Claude Code's updates for the catalog {catalog}, which setup switched on, stay on: "
                     + (f"{', '.join(plain(x)[0] for x in others)}, from the same catalog, {'is' if len(others) == 1 else 'are'} "
                        "installed here, and the switch counts for every plugin from it" if others else
                        "whether another plugin from it is installed here could not be read from " + src["list"]) + f". {by_hand}")
            return
        if "was" not in kept:
            try:
                copied = part_of(json_there(host, known) or {}, catalog, known).get("autoUpdate") is True
            except ValueError:
                pass  # not read: the word goes, and the reading at the end says that it could not be read
        if copied or "was" in kept:
            ours["autoUpdate"] = False if copied else kept["was"]
        else:
            del ours["autoUpdate"]
        if not kept["had_entry"] and set(ours) <= {"source"}:
            del extra[catalog]
        if not kept["had_list"] and not extra:
            d.pop("extraKnownMarketplaces", None)
        journal(host, "write", f"autoUpdate for the catalog {catalog} in {path} "
                + ("set to false" if copied else "put back as it was before setup"))
        if kept["made_file"] and not d:
            if host.read_whole(path) != raw:
                raise ValueError(f"{path} changed while this tool worked on it")
            host.delete_persons(path)
        else:
            persons_json_out(host, path, raw, d)
    except (OSError, ValueError) as e:
        rep.warn(f"Claude Code's updates for the catalog {catalog}, which setup switched on, were not switched off again: "
                 f"{e if isinstance(e, ValueError) else e.strerror or type(e).__name__}. {by_hand}")
        return
    answer, words = updates_switch(host, src)
    if copied and answer == "off":
        rep.ok(f"Claude Code's updates for the catalog {catalog} are off again, as before setup. This left \"autoUpdate\": false "
               f"on that catalog's entry in {path}: no word stood there before, but Claude Code has copied setup's word into its "
               f"own list, {known}, and without the false it would go on updating")
    elif answer == "off":
        rep.ok(f"Claude Code's updates for the catalog {catalog} are put back as they were before setup, in {path}, and "
               "read off now")
    else:
        rep.warn(f"{path} " + ("says false for them now" if copied else "is put back as it was before setup")
                 + f", and Claude Code's updates for the catalog {catalog} "
                 + (f"still read on, {words}" if answer == "on" else f"could not be read: {words}") + f". {by_hand}")


def watch_timer_now(host: Host) -> tuple[str, str, str, str]:
    """R152, R153 (A SETTING SAYS WHAT WAS ASKED FOR, NOT WHAT IS THERE; AN ERROR IS NEVER AN ABSENCE, its three answers): the
    watch's timer as systemd reads it at this moment. Returns (runs, boot, words): runs is "yes" (is-active active),
    "no" (inactive or failed) or "unread"; boot is "yes" (is-enabled enabled), "no" (disabled, masked, masked-runtime,
    or enabled-runtime, which does not outlast a restart) or "unread"; words say both as read; the last, is-enabled's
    part alone. Any other word, or no word, is not read: never taken for on or off."""
    if host.system() == "Windows":  # G8.55: its task; it starts with the person's sign-in, not with the computer
        kind, got = task_read(host)
        if kind == "unread":
            return "unread", "unread", f"whether it is there could not be read ({got['why']})", "not read"
        words = ("Windows has no such task" if kind == "gone" else "Windows reads its task switched on" if got["Enabled"] == "True" else
                 "Windows reads its task switched off")
        on = "yes" if words.endswith(" on") else "no"
        return on, on, words, words
    timer = f"{WATCH_UNIT}.timer"
    rc, out = host.run(systemctl("is-active", timer))
    w = (words_of(out) or [""])[0]
    runs = "yes" if w == "active" else "no" if w in ("inactive", "failed") else "unread"
    run_w = "" if runs != "unread" else f"whether it runs could not be read ({first_words(rc, out)})"
    rc, out = host.run(systemctl("is-enabled", timer))
    e = (words_of(out) or [""])[0]
    boot = ("yes" if e == "enabled" else
            "no" if e in ("disabled", "masked", "masked-runtime", "enabled-runtime") else "unread")
    boot_w = ("" if boot != "unread" else
              f"whether it starts when this computer restarts could not be read ({first_words(rc, out)})")
    if runs != "unread" and boot != "unread":
        words = f"systemd reads it {w} and {e}"
    elif runs != "unread":
        words = f"systemd reads it {w}; {boot_w}"
    elif boot != "unread":
        words = f"{run_w}; systemd reads it {e}"
    else:
        words = f"{run_w}; {boot_w}"
    return runs, boot, words, boot_w or f"read {e}"


def watch_timer_line(host: Host, now: dt.datetime) -> tuple[str, str]:
    """R152: status says the watch runs only from its timer read now (active and enabled); otherwise what was read,
    with the one step. The heartbeat's time is said beside it by the caller."""
    runs, boot, words, _ = watch_timer_now(host)
    head = f"the watch's timer, read at {hms(now)}: {words}"
    if runs == "yes" and boot == "yes":
        return "ok", head
    if runs == "no":
        return "warn", f"{head}: the watch is not running now. {TASK_AGAIN}" if host.system() == "Windows" else (
                        f"{head}: the watch is not running now. {C0}sudo systemctl start {WATCH_UNIT}.timer{C1}, "
                        "or setup again")
    if runs == "yes" and boot == "no":
        return "warn", (f"{head}: it runs now, and does not start again when this computer restarts. Setup again "
                        "turns it back on")
    return "warn", f"{head}: so whether the watch runs is not said; status again later"


def hold_lift_words(host: Host, repos: list[str]) -> str:
    """R153: "lifts by itself once this computer has restarted" only with the watch's timer read enabled now (the
    watch lifts the hold); otherwise what was read, and what lifts the hold instead (resume, by name)."""
    _, boot, _, boot_w = watch_timer_now(host)
    steps = " and ".join(f"{C0}resume {rp}{C1}" for rp in repos) or f"{C0}resume REPO{C1}"
    if host.system() == "Windows":  # G8.60: the watch's task starts with the person's sign-in
        if boot == "yes":
            return ("lifts by itself after a restart, once you signed in again and GitHub reads the runner online (the watch does it; "
                    "Windows reads its task switched on now). Use Restart, not Shut down: a start after Shut down may not count as a "
                    f"restart to Windows, and then {steps} lifts it")
        return (f"{'does not lift by itself: ' + boot_w if boot == 'no' else 'lifts by itself only if the task of the watch is on, and that was ' + boot_w}. "
                f"After the restart, {steps} lifts it")
    if boot == "yes":
        return ("lifts by itself once this computer has restarted and GitHub reads the runner online again (the watch "
                "does it; its timer is read enabled now)")
    if boot == "no":
        return (f"does not lift by itself: the watch's timer is {boot_w} now, so it does not "
                f"start when this computer restarts. After the restart, {steps} lifts it (setup again turns the "
                "watch back on)")
    return (f"is lifted by the watch after the restart only if its timer starts then, and {boot_w}. "
            f"If the hold stays after the restart, {steps} lifts it")


CLOCK_SET_S = 60  # R334: the wall clock and the waking time disagreeing by more than this is a clock that was set


def clock_changed_words(every: int) -> str:
    return f"the clock changed since the last pass; the next pass is within {minutes(every)}"


def watch_heartbeat(data: dict, now: dt.datetime, slept_now: float | None = None, awake_now: float | None = None,
                    boot_now: str = "") -> tuple[bool, str]:
    """G5.3: a heartbeat older than three intervals of waking time is "the watch is not running". R83: the watch's
    timer counts only waking time, so time this computer slept since the last pass is not counted against it. R334:
    the heartbeat's age is read by this computer's waking time where the pass kept it in this same start of the
    computer, so a clock set forward or back is said as that, never as a stopped watch or a time to come."""
    w = data.get("watch") or {}
    every = int(w.get("every_s") or WATCH_EVERY_S)
    last = parse_stamp(w.get("time"))
    if last is None:
        return False, "the watch is not running: it has never written a heartbeat"
    age = (now - last).total_seconds()
    slept_then = w.get("slept_s")
    slept = (max(0.0, slept_now - slept_then)
             if isinstance(slept_now, (int, float)) and isinstance(slept_then, (int, float)) else 0.0)
    awake_then = w.get("awake_s")
    if (isinstance(awake_now, (int, float)) and isinstance(awake_then, (int, float)) and boot_now
            and w.get("boot") == boot_now and awake_now >= awake_then):
        awake = awake_now - awake_then  # R334: waking time since the pass, whatever the clock was set to
        changed = age < 0 or abs(age - (awake + slept)) > CLOCK_SET_S
        if awake > 3 * every:
            return False, (f"the watch is not running: its last pass was {minutes(awake)} of waking time ago (it runs "
                           f"every {minutes(every)})" + ("; this computer's clock was changed since" if changed else ""))
        if changed:
            return True, clock_changed_words(every)
    elif age < 0:  # R334: a pass stamped later than this clock, read with nothing better: never a time to come
        return True, clock_changed_words(every)
    if age > 3 * every and age - slept <= 3 * every:
        return True, (f"the watch ran {minutes(age)} ago, at {hms(last)}; this computer slept {minutes(slept)} since, "
                      f"and the watch's timer counts only waking time: its next pass comes within {minutes(every)} "
                      "of waking time")
    if age > 3 * every:
        return False, (f"the watch is not running: its last heartbeat was {minutes(age)} ago, at {hms(last)} "
                       f"(it runs every {minutes(every)})")
    return True, f"the watch ran {minutes(age)} ago, at {hms(last)} (every {minutes(every)})"


def heartbeat_here(host: Host, data: dict, now: dt.datetime) -> tuple[bool, str]:
    """watch_heartbeat with this computer's own reads: its time asleep (R83), its waking time and its start (R334)."""
    return watch_heartbeat(data, now, host.slept_s(), getattr(host, "awake_s", lambda: None)(), boot_id(host))


def up_s(host: Host) -> float | None:
    """Seconds since this computer started; None when that was not read."""
    try:
        return float(words_of(host.read("/proc/uptime") or "")[0])
    except (IndexError, ValueError):
        return None


def first_pass_to_come(host: Host, data: dict, now: dt.datetime) -> str | None:
    """R298 (G5.34): this computer started so lately that the watch's first pass is still to come: an old heartbeat
    then says the computer was off, not that the watch is stopped. The words for that, or None where it is not so or
    the start was not read. The caller has read the timer as on. R395 (G8.90): on Windows the same holds after setup, whose
    task runs its first pass within one interval."""
    up, last = up_s(host), parse_stamp((data.get("watch") or {}).get("time"))
    if last is None and host.system() == "Windows":
        every = int((data.get("watch") or {}).get("every_s") or WATCH_EVERY_S)
        made = max(filter(None, (parse_stamp(m.get("time")) for m in (data.get("runners") or {}).values())), default=None)
        if made is None or not 0 <= (now - made).total_seconds() <= every + FIRST_PASS_GRACE_S:
            return None
        return (f"setup made the watch {minutes((now - made).total_seconds())} ago, and its first pass comes within {minutes(every)} of that "
                f"while you are signed in to Windows. A job that lands before it waits for it, up to {minutes(HOLD_WAIT_S)}")
    if up is None or up > FIRST_PASS_BY_S or last is None:
        return None
    return (f"this computer started {minutes(up)} ago, and the watch's first pass comes about {minutes(FIRST_PASS_S)} "
            f"after a start; its last one was at {hms(last)}. A job that lands before it waits for it, up to "
            f"{minutes(HOLD_WAIT_S)}")


@record_guard
def status(repo: str | None = None, host: Host | None = None, gh: GitHub | None = None, out=None,
           wait_warn_s: int = WAIT_WARN_S, rerun: int | None = None) -> int:
    """G5.1 to G5.4, G5.12, G5.13 (and G5.7, G5.14 through name_cut_jobs): read only, unless `--rerun JOB`."""
    host = host or Host()
    return status_read(host, gh or GitHub(host), Report(out), repo, wait_warn_s, rerun)


def status_read(host: Host, gh: GitHub, rep: Report, repo: str | None, wait_warn_s: int = WAIT_WARN_S, rerun: int | None = None,
                shown: bool = True) -> int:
    """G5.1, G8.55: what status reads and says, the same on each system but for what it reads of this computer. Not shown
    (R348): the watch reads the outcome with it, so nothing is marked as told to the person."""
    windows = host.system() == "Windows"
    if shown and home_unread(host):  # R399
        rep.warn(home_unread(host))
    data = load_state(host)
    runners = data.get("runners") or {}
    repos = [repo] if repo else sorted(runners)
    cut = sorted(r for r in {**(data.get("setting_up") or {}), **{k: v for k, v in runners.items()
                                                                   if v.get("unfinished")}} if not repo or r == repo)
    if cut:  # R155 (rule 11): a setup cut part-way is said as what is left of it, never as "no runner of ours"
        for rp in cut:
            if windows:
                rep.stop(f"a setup of {rp} here was cut part-way. Your next step: {C0}uninstall {rp}{C1} takes away what it made, read back; "
                         "then setup again")
                continue
            items = what_setup_left(gh, host, rp)
            rep.stop(f"a setup of {rp} here was cut part-way, and this is left of it: "
                     + ("; ".join(items) if items else "nothing, read now")
                     + f". Your next step: {C0}setup {rp}{C1} finishes it; or {C0}uninstall {rp}{C1} takes it away, read back")
        return rep.code()
    if not repos or any(r not in runners for r in repos):
        if lost_stop(host, rep, data):  # R210: never sent to setup over what carries this tool's names
            return rep.code()
        rep.stop(f"no runner of ours serves {repo} on this computer: {C0}setup {repo}{C1} sets one up" if repo else
                 f"no runner of ours on this computer: {C0}look {PLACEHOLDER}{C1}, then {C0}setup {PLACEHOLDER}{C1}, sets one up, "
                 f"{PLACE_WORDS}")
        return rep.code()
    first, rest = [], []  # G5.4's why, then G5.13's warns, come first
    red, unread, waits, holds = [], [], [], []  # R340: what the last line, the outcome, is made of
    now = host.now()
    for rp in repos:
        mine = runners[rp]
        ps = mine.get("public_stop")
        if ps:
            first.append(("stop", public_words(rp, public_now(gh, host, rp, mine), windows) + ". Anyone's fork can ask a "
                                  "public repository's runner for a job"))
        s_r, r = read_runner(gh, rp, mine["name"])
        gh_at = host.now()
        active, worker, at, worker_why = computer_side(host, mine)
        if s_r != 200:
            first.append(("warn", f"GitHub could not be read for {rp}'s runners now "
                                  f"({code_said(s_r, gh) if s_r else answer_named(0, gh)}): what this says "
                                  "of GitHub's side is not read; status again later"))
            unread.append(f"{rp}'s runners ({answer_told(s_r, gh)})")
        elif r is None:
            red.append(f"GitHub lists no runner of ours for {rp}, so no job of it lands here")
            if mine.get("gone_on_github") or active in ("active", "activating"):
                first.append(("warn", gone_words(rp, mine)))
        word, sides = both_sides_words(r, gh_at, active, worker, at, s_r == 200, worker_why)
        held = r is not None and sorted(x.get("name") for x in r.get("labels", [])) == [HELD_LABEL]
        hold_words = ""
        if held:
            why = mine.get("held_for") or "a hold"
            hold_words = f"; held for {why} since {mine.get('held_at', 'a time not written')}"
            holds.append(f"{rp} is held ({why}), so a new job of it waits until the hold ends")
        # The first word is the worst true thing (P2, 2026-11-23: `ok ...: not ready` while a job waited).
        rest.append(("ok" if word in ("idle", "busy") and not held else "warn",
                     f"{mine['name']} for {rp}: {word}. {sides}; {survey_words(data, rp)}{hold_words}"))
        # G11.4 (R74): GitHub has shown it offline for more than two watch intervals while its service runs here.
        # R86: the watch reads GitHub once a pass, so the line says what was read (each pass, and now), not that
        # GitHub showed it offline the whole span: between passes it may have been online.
        since = parse_stamp(mine.get("offline_since"))
        every = int((data.get("watch") or {}).get("every_s") or WATCH_EVERY_S)
        # R85: counted in waking time, as the watch's own timer is: a computer that slept was not offline meanwhile
        slept_then, slept_now = mine.get("offline_slept_s"), host.slept_s()
        asleep = (max(0.0, slept_now - slept_then)
                  if isinstance(slept_now, (int, float)) and isinstance(slept_then, (int, float)) else 0.0)
        awake = (now - since).total_seconds() - asleep if since else 0.0
        if (since and r is not None and r.get("status") != "online" and active == "active" and worker == []
                and awake > 2 * every):
            red.append(f"GitHub has shown our runner for {rp} offline since {hms(since)} while its service runs here")
            span = minutes((now - since).total_seconds()) + (f", {minutes(awake)} of it awake" if asleep else "")
            first.append(("warn", f"{mine['name']} for {rp}: GitHub has shown it offline at every watch pass "
                                  f"since {hms(since)} ({span}), and now, while its service runs here, so no job "
                                  "lands on it. A runner usually comes back by itself within a few minutes of a wake "
                                  "or of the network returning; this one has not. "
                                  + (service_afresh(mine) if windows else f"{C0}drain {rp} --stop{C1}, then "
                                     f"{C0}resume {rp}{C1}, starts it fresh (each asks for the admin password once)")))
        elif r is not None and r.get("status") != "online":
            red.append(f"GitHub shows our runner for {rp} {r.get('status') or 'with no status'} now")
        no_land, not_read = next_job_lands(rp, mine, r, held, active, worker_why)
        red += no_land
        unread += not_read
        # R87: a job held at our memory limit, found so by the watch HELD_PASSES passes in a row, while it still runs.
        if (mine.get("memory_held") or {}).get("passes", 0) >= HELD_PASSES and worker:
            first.append(("warn", memory_held_words(rp, mine, read_records(host, mine["folder"]))))
        # The queue (G5.1) and the jobs waiting behind our hold (G5.13).
        waiting, q_unread = queued_jobs(gh, rp)
        ours_ = set(mine.get("labels") or [our_label(host.system())])
        q = [j for j in waiting if set(j["labels"]) & ours_ and not set(j["labels"]) & (set(OUR_LABELS.values()) - ours_)]  # G8.61
        blocked_by = ("our hold (" + (mine.get("held_for") or "a hold") + ")" if held else
                      "our runner being offline or asleep" if r is None or r.get("status") != "online" else None)
        summary = []
        if q:
            oldest = min((j["created"] for j in q if j["created"]), default=None)
            line = (f"queue for {rp}: {'at least ' if q_unread else ''}{len(q)} job(s) waiting for our runner, the oldest for "
                    f"{minutes((now - oldest).total_seconds()) if oldest else 'a time not read'}")
            if blocked_by:  # never `ok` first while a job waits on a runner that cannot take it
                summary.append(("warn", f"{line}, behind {blocked_by}. "
                                      + (hold_on_windows(rp, mine) if held and windows else
                                         f"{C0}resume {rp}{C1} lets them land here" if held and mine.get("held_for") in
                                         (None, "drain") else
                                         "The hold lifts by itself (see the line below)" if held else
                                         service_afresh(mine) if windows else
                                         f"Start this computer's runner: {C0}resume {rp}{C1} (it asks for the admin "
                                         f"password once; {C0}setup {rp}{C1} again if it does not come back)")))
            else:
                rest.append(("ok", line))
        elif not q_unread:
            rest.append(("ok", f"queue for {rp}: no run, not begun or under way, has a job waiting for our runner"))
        for j in q:  # R340: each job for this computer, whatever keeps it waiting
            age = (now - j["created"]).total_seconds() if j["created"] else None
            if age is None:
                unread.append(f"how long job '{j['name']}' of {rp} has waited")
            elif age > wait_warn_s:
                red.append(f"job '{j['name']}' ({j['workflow']}) of {rp} has waited {minutes(age)}"
                           + (f" behind {blocked_by}" if blocked_by else ", with our runner online"
                              + (" and at work on another job" if r.get("busy") else "")))
            else:
                waits.append(max(0.0, age))
        if q_unread:  # R235: what was not read is never "no job waiting"
            unread.append(f"the whole queue of {rp}")
            rest.append(("warn", f"queue for {rp}: not read whole, so whether {'more jobs wait' if q else 'a job waits'} "
                                 f"for our runner is not known: {q_unread}"))
        starts = github_starts(gh, rp)  # R333: whether GitHub starts jobs at all, read now
        for kind, text in starts:
            (first if kind == "stop" else rest).append(("warn" if kind == "told" else kind, text))
        n = sum(kind == "warn" for kind, _ in starts)  # named once in the outcome, however many reads failed
        unread += [f"whether GitHub starts the jobs of {rp} (see its line{'s' if n > 1 else ''} above)"] if n else []
        lost, lost_unread = given_up(gh, rp, ours_, now)
        red += lost
        unread += [lost_unread] if lost_unread else []
        rest.append(last_job_line(host, rp, mine, now))  # G5.17 (R105)
        if blocked_by:
            for j in q:  # G5.13's per-job warnings first, then the queue's summary
                age = (now - j["created"]).total_seconds() if j["created"] else 0
                if age > wait_warn_s:
                    first.append(("warn", f"job '{j['name']}' ({j['workflow']}) of {rp} has waited {minutes(age)} behind "
                                          f"{blocked_by}; GitHub cancels a job that waits {GITHUB_GIVES_UP_H} hours. "
                                          + (service_afresh(mine) + ", or move the job back" if windows and not held else
                                             hold_on_windows(rp, mine) + ", or move the job back" if windows else
                                             f"{C0}resume {rp}{C1} lets it land here" if held else
                                             f"Start this computer's runner ({C0}resume {rp}{C1}), or {C0}drain {rp}{C1} and "
                                             "move the job back")))
        first.extend(summary)
        if not windows:
            rest.extend(name_cut_jobs(gh, host, rp, mine, data, rerun))
        else:
            rest.append(version_lacks("read on Windows whether a restart or a sleep cut a job: GitHub shows such a job as failed"))
            if rerun is not None:
                first.append(("stop", f"on Windows this version runs no job again: job {rerun} was not run again. On the run's page on GitHub, "
                                      "Re-run jobs does it"))
    ok_, words = heartbeat_here(host, data, now)
    kind, timer = watch_timer_line(host, now)  # R152: the timer read now; the heartbeat's time beside it
    started = first_pass_to_come(host, data, now) if not ok_ and kind == "ok" else None  # R298
    ok_, words = (True, started) if started else (ok_, words)
    rest.append(("ok" if ok_ and kind == "ok" else "warn", f"{timer}; heartbeat: {words}"))
    if kind != "ok" and ok_:  # R340: a watch silent already is a stop line; one that ends now refuses each job in minutes
        runs = watch_timer_now(host)[0]
        red += ["the watch is not running now (its line above says the way back)"] if runs == "no" else []
        unread += ["whether the watch's timer runs"] if runs not in ("yes", "no") else []
    held = held_passes(host)  # R208: how many passes were skipped since the last whole one
    if held:
        rest.append(("warn", f"the watch's last whole pass was at {last_whole_pass(host)}; {held} pass(es) skipped "
                             "since, each finding this tool's record held by another of its commands (the journal "
                             f"names which); at {SEEN_PASSES} in a row the watch ends failed"))
    if _LOCK["readonly"]:
        rest.append(("ok", f"this tool's record is held by {_LOCK['held_by']}: status read it as it stands and "
                           "saved nothing"))
    rest.append(copy_version_line(host, repos[0] if len(repos) == 1 else None, tool_copy(data)))  # G4.10; R193: one known name
    rest += [hooks_line(host, rp, data["runners"][rp]) for rp in repos if data["runners"][rp].get("unit")] if not windows else []  # R307
    updates = updates_line(host, data)  # R367
    rest += [updates] if updates else []
    for parsed in parsed_lines(host, data) if not windows else ():  # R190: what systemd parsed, word for word
        (first if parsed[0] == "stop" else rest).append(parsed)
    rest += held_lines_on_windows(host, data) if windows else held_lines(host, data)  # R294
    gone = skill_folder_line(host, data)  # G6.12: the skill removed, the runner goes on, said with the way off
    if gone:
        first.append(gone)
    w = data.get("watch") or {}
    every = int(w.get("every_s") or WATCH_EVERY_S)
    for rp in repos:  # G5.15: a blind watch is a stop line, first, never "ok"
        b = (w.get("blind") or {}).get(rp)
        if b:
            first.insert(0, ("stop", blind_words(rp, b, every)))
    gate = gh.login_gate()  # R160: this run's own gh has no login it can read: said first, with the one step
    if gate:
        rp0 = repos[0] if repos else None
        first.insert(0, ("stop", f"{gate}. So nothing GitHub would say is read in this status. Your way out: "
                                 + (f"in your own terminal, {login_step(host)} (run {C0}look {rp0 or 'REPO'}{C1} first: "
                                    "it says where your login is now, and what that step keeps where, before you "
                                    "choose it)" if NO_LOGIN in gate else
                                    "settle what it says, then status again")))
    if not ok_:
        never = windows and not (data.get("watch") or {}).get("time")  # R395
        first.insert(0, ("stop", ("the watch has not run since setup" if never else "the watch is not running")
                                 + ", so the job hook here refuses each job before its first step " + HOOK_CAVEAT
                                 + (" until the watch has read the repository private. " if never else
                                    " until the watch reads the repository private again. ")
                                 + ("It runs only while you are signed in to Windows. " if windows else "") + "Your way out: "
                                 + (TASK_AGAIN if windows else f"{C0}sudo systemctl start {WATCH_UNIT}.timer{C1}, or setup again")))
    cc = data.get("cost_change")
    if cc and not cc.get("told") and shown:  # G5.10: told once, at the next status, first
        first.insert(0, ("warn", cost_change_words(cc)))
        fresh = load_state(host)  # never write back an older copy of what other steps saved meanwhile
        if fresh.get("cost_change"):
            fresh["cost_change"]["told"] = stamp(now)
            save_state(host, fresh)
    rh = data.get("restart_hold")
    if rh:
        lift = hold_lift_words(host, list(rh.get("repos") or []))  # R153: from the timer read now
        rest.append(("ok" if lift.startswith("lifts by itself") else "warn",
                     f"held for a restart since {rh['time']} ({', '.join(rh.get('repos') or [])}): the hold {lift}"))
    rest += ask_line(data)  # R348
    for kind, text in first + rest:
        {"ok": rep.ok, "warn": rep.warn, "stop": rep.stop, "need": rep.need}[kind](text)
    if any("stopped by this computer's memory limit" in text for _, text in first + rest):
        rep.tell(MEMORY_TRADE_OFF)  # G7.14: said where a job the cap stopped is named
    stops = sum(kind == "stop" for kind, _ in first + rest) - (1 if gate else 0)
    if gate:  # a login that could not be read is a read that failed, not a job that was not taken
        unread.insert(0, "GitHub's side, as this login could not be read")
    if stops:
        red.append(f"{stops} stop line{'s' if stops > 1 else ''} above")
    rep.red = red
    rep.outcome, kind, text = outcome_line(now, repos, red, unread, waits, holds, wait_warn_s)  # R340: the last line
    {"ok": rep.ok, "warn": rep.warn}[kind](text)
    return rep.code()


def gone_words(repo: str, mine: dict) -> str:
    return (f"GitHub no longer lists our runner {mine['name']} for {repo}. GitHub removes a runner it has not seen "
            "connect for more than 14 days (a computer away or switched off that long), and the watch takes it off a "
            "repository that is no longer private. GitHub hands it no job now. Run "
            + (f"{C0}uninstall {repo}{C1}, then setup again: it registers the runner anew with your login" if mine.get("windows") else
            f"{C0}setup {repo}{C1} again: it stops what is left of the runner here, then registers it again with your login, keeping its "
            "folders and labels"))


CANCELED = "The operation was canceled."
RECORDS_KEPT = 30  # the last jobs read back by `status`
MATCH_S = 300  # a record and GitHub's job are the same job when they started this close together


def last_job_line(host: Host, repo: str, mine: dict, now: dt.datetime) -> tuple[str, str]:
    """G5.17 (R105): when GitHub last handed a job to this runner, from this computer's own record of each start. A
    job GitHub never hands over (a schedule that is late or does not come) is GitHub's side, and this says so."""
    path = os.path.join(mine["records"], "jobs.log") if mine.get("windows") else records_dir_of(mine.get("folder") or "") + "/jobs.log"
    text = host.read(path)
    if text is None and host.there(path) is not False:  # no admin rights: the watch runs this too
        return "warn", f"when GitHub last handed a job of {repo} to this runner could not be read here ({path})"
    starts = [x.split(" ", 5) for x in lines_of(text or "") if x.startswith("start ")]
    starts = [x for x in starts if len(x) == 6 and x[1].isdigit()]
    if not starts:
        return "ok", (f"GitHub has not handed this runner a job of {repo} yet. A job GitHub does not hand over (a "
                      "schedule there can be late, or not come) is on GitHub's side; the lines above show whether "
                      "this runner is connected and waiting")
    t = dt.datetime.fromtimestamp(int(starts[-1][1]), dt.timezone.utc)
    return "ok", (f"the last job GitHub handed this runner started at {hms(t)}, "
                  f"{minutes(max(0.0, (now - t).total_seconds()))} ago ('{starts[-1][5]}' of {repo})")


def read_records(host: Host, folder: str) -> list[dict]:
    """The job hooks' lines (G5.7, G5.14): each start, with its end if the computer saw one."""
    jobs: list[dict] = []
    for line in lines_of(host.read(records_dir_of(folder) + "/jobs.log") or "")[-4 * RECORDS_KEPT:]:
        parts = line.split(" ", 5)
        if len(parts) < 6 or parts[0] not in ("start", "end", "refused-public", "refused-stale") or \
                not parts[1].isdigit():
            continue
        kind, t, run, attempt, oom, name = parts
        rec = {"t": int(t), "run": run, "attempt": attempt, "oom": int(oom) if oom.isdigit() else None, "job": name}
        if kind == "start":
            jobs.append({"start": rec, "end": None})
        else:
            if kind.startswith("refused-"):
                rec["refused"] = kind[len("refused-"):]  # G5.15: the hook refused it (the end hook still runs after)
            for j in reversed(jobs):
                if j["end"] is None and (j["start"]["run"], j["start"]["attempt"]) == (run, attempt):
                    j["end"] = rec
                    break
    return jobs[-RECORDS_KEPT:]


def unix_of(value: str) -> int | None:
    m = re.search(r"@(\d+)", value or "")
    return int(m.group(1)) if m else None


# systemd-sleep's line when the computer goes to sleep: "Entering sleep state 'suspend'..." in older systemd,
# "Performing sleep operation 'suspend'..." in systemd 255 (seen on a stock Ubuntu 24.04, 2026-11-23).
SLEEP_ENTERED = re.compile(r"Entering sleep state|Performing sleep operation")


def computer_record(host: Host, unit: str) -> dict:
    """What this computer itself knows: when the runner's service last started and stopped, when it booted, when it
    slept, and the slice's kill count now."""
    rc, out = host.run(systemctl("show", unit, "-p", "ActiveEnterTimestamp", "-p", "InactiveEnterTimestamp",
                                 "--timestamp=unix"))
    tardy = []  # R266: the reads that gave no answer in time; a job is never judged from a record missing them
    if late(out):
        tardy.append(late_words(f"systemctl, asked when {unit} last started and stopped,", out, "so that was not read"))
    got = dict(x.split("=", 1) for x in lines_of(out) if "=" in x) if rc == 0 else {}
    m = re.search(r"^btime (\d+)$", host.read("/proc/stat") or "", re.M)
    rc, out = host.run(journalctl("-u", "systemd-suspend.service", "-o", "short-unix", "--since", "-3d"))
    if late(out):
        tardy.append(late_words("journalctl, asked when this computer slept,", out, "so that was not read"))
    sleeps = [int(float(words_of(x)[0])) for x in (lines_of(out) if rc == 0 else [])
              if re.search(SLEEP_ENTERED, x) and re.match(r"^\d+(\.\d+)?\s", x)]
    oom = re.search(r"^oom_kill (\d+)$", host.read(MEMORY_EVENTS) or "", re.M)
    # systemd keeps only the LAST start and stop times (seen: a reboot replaced the record of an earlier stop), so
    # every stop of the runner's unit is also read from its journal.
    rc, out = host.run(journalctl("-u", unit, "-o", "short-unix", "--since", "-3d"))
    if late(out):
        tardy.append(late_words(f"journalctl, asked when {unit} stopped,", out, "so that was not read"))
    stops = [int(float(words_of(entry)[0])) for entry in (lines_of(out) if rc == 0 else [])
             if re.match(r"^\d+(\.\d+)?\s", entry)
             and re.search(r"Stopping |Stopped |Failed with result|Deactivated", entry)]
    for k in ("ActiveEnterTimestamp", "InactiveEnterTimestamp"):
        if unix_of(got.get(k, "")):
            stops.append(unix_of(got[k]))
    return {"started": unix_of(got.get("ActiveEnterTimestamp", "")), "stopped": unix_of(got.get("InactiveEnterTimestamp", "")),
            "stops": sorted(set(stops)), "boot": int(m.group(1)) if m else None, "sleeps": sleeps,
            "oom": int(oom.group(1)) if oom else None, "late": tardy}


def github_job(gh: GitHub, repo: str, rec: dict, runner_name: str) -> dict | None:
    if not rec["run"].isdigit():
        return None
    s, d = gh.api("GET", f"repos/{repo}/actions/runs/{rec['run']}/jobs?filter=all&per_page=100")
    best = None
    for j in ((d or {}).get("jobs", []) if s == 200 else []):
        st = parse_stamp(j.get("started_at"))
        if j.get("runner_name") != runner_name or st is None:
            continue
        if rec["attempt"].isdigit() and j.get("run_attempt") not in (None, int(rec["attempt"])):
            continue
        gap = abs(st.timestamp() - rec["t"])
        if gap <= MATCH_S and (best is None or gap < best[0]):
            best = (gap, j)
    return best[1] if best else None


NOTES_TRIES = 12  # R345: about an hour of the watch's passes; a login may never be allowed to read a job's notes


def judge_cut(job: dict, notes: list[str], start: dict, end: dict | None, until: int, here: dict,
              oom_after: int | None) -> tuple[str, str] | None:
    """G5.7, G5.14: a job is named only when BOTH sides agree. GitHub: the job failed. This computer: its memory
    limit killed something during the job (the slice's kill count rose), or the job had no end here and the service
    stopped or restarted, or the computer booted or slept, during it. A job that came through a sleep is not cut."""
    if job.get("conclusion") != "failure":
        return None
    if end is not None and end.get("refused"):  # G5.15: both sides: this computer's record, and GitHub's failure
        return "refused", ("GitHub's own record of the event, or the watch, saying the repository is not private"
                           if end["refused"] == "public" else
                           f"the watch not having read the repository private in the last {SEEN_PASSES * WATCH_EVERY_S // 60} minutes")
    t0 = start["t"]
    if start["oom"] is not None and oom_after is not None and oom_after > start["oom"]:
        return "killed", "this computer's memory limit"
    gh_cut = any(s.get("conclusion") == "cancelled" for s in job.get("steps") or []) or any(CANCELED in n for n in notes)
    if not gh_cut:
        return None
    if end is None:
        if here.get("boot") and t0 < here["boot"] <= until:
            return "cut", "a restart of this computer"
        if any(t0 < s <= until for s in here.get("stops") or []):
            return "cut", "a stop of this computer's runner service"
    window_end = end["t"] if end else until
    if any(t0 < s <= window_end for s in here.get("sleeps") or []):
        return "cut", "this computer going to sleep"
    return None


def name_cut_jobs(gh: GitHub, host: Host, repo: str, mine: dict, data: dict, rerun: int | None) -> list:
    """G5.7, G5.14: name the jobs a cut or our memory limit stopped, never as the person's test failing; offer each
    a run again, once, only on the person's word (`status --rerun JOB_ID`)."""
    lines = []
    recs = read_records(host, mine["folder"])
    here = computer_record(host, mine["unit"])
    now = int(host.now().timestamp())
    named = {}
    waiting = False
    keys = {f"{j['start']['run']}/{j['start']['attempt']}/{j['start']['t']}" for j in recs}
    settled = {k: v for k, v in ((mine.get("settled_jobs") or {}).items()) if k in keys}
    tries = {k: v for k, v in (mine.get("notes_unread") or {}).items() if k in keys}  # R345: how often each job's notes were not read
    fresh_settled = len(settled) != len(mine.get("settled_jobs") or {})
    for i, j in enumerate(recs):
        nxt = recs[i + 1]["start"] if i + 1 < len(recs) else None
        until = nxt["t"] if nxt else now
        if j["end"] is not None:
            oom_after = j["end"]["oom"]
        else:
            oom_after = nxt["oom"] if nxt else here.get("oom")
        if j["end"] is None and nxt is None and pids_or_unread(host, mine["folder"], "Runner.Worker"):
            continue  # still running, or not read (R167: never named cut from a read that could not answer)
        key = f"{j['start']['run']}/{j['start']['attempt']}/{j['start']['t']}"
        done_ = settled.get(key)
        if done_ is not None:  # R90: a finished job is read from GitHub once, then judged from what was kept
            if not done_.get("verdict"):
                continue
            g, verdict, kept = ({"id": done_["id"], "name": done_.get("name"), "workflow": done_.get("workflow")},
                                tuple(done_["verdict"]), True)
            if not g["workflow"]:  # G5.18: settled before the workflow was kept; read it once now
                g["workflow"] = workflow_of_run(gh, repo, j["start"]["run"])
                if g["workflow"]:
                    done_["workflow"] = g["workflow"]
                    fresh_settled = True
        else:
            if here.get("late"):  # R266: a job is judged only from this computer's whole record; kept unjudged,
                waiting = True     # and read again at the next run, so a late read never settles it with no verdict
                continue
            g = github_job(gh, repo, j["start"], mine["name"])
            if g is None or g.get("status") not in (None, "completed") or g.get("conclusion") is None:
                continue  # not on GitHub yet, or not finished there: read again next time
            verdict = None
            if g.get("conclusion") == "failure":
                s, notes = gh.api("GET", f"repos/{repo}/check-runs/{g['id']}/annotations")
                read = s == 200 and isinstance(notes, list)
                verdict = judge_cut(g, [n.get("message") or "" for n in notes] if read else [], j["start"], j["end"], until, here, oom_after)
                if verdict is None and not read and str(g["id"]) not in (data.get("named") or {}):
                    could = judge_cut(g, [CANCELED], j["start"], j["end"], until, here, oom_after)
                    if could and tries.get(key, 0) + 1 < NOTES_TRIES:  # R345: the notes could decide it, so it stays unjudged
                        tries[key] = tries.get(key, 0) + 1
                        fresh_settled = True
                        g["workflow"] = workflow_of_run(gh, repo, j["start"]["run"])
                        when = hms(dt.datetime.fromtimestamp(j["start"]["t"], dt.timezone.utc))
                        lines.append(("warn", f"whether {stopped_job_words(g, j['start']['run'], when)} was cut by {could[1]} could not be read: "
                                              "GitHub's notes on that job were not read ("
                                              + ("its answer was not a list of notes" if s == 200 else f"{answer_told(s, gh)}")
                                              + "). They are read again at the next status or watch pass"))
                        continue
                    verdict = ("unread", could[1]) if could else None  # the last try: named, with what was not read
            kept = (data.get("named") or {}).get(str(g["id"]))
            if verdict is None and kept:
                verdict = (kept["kind"], kept["why"])  # named once, while this computer still had its record
            if verdict is not None:
                g["workflow"] = workflow_of_run(gh, repo, j["start"]["run"])  # G5.18 (R118): which of the person's jobs
            tries.pop(key, None)
            settled[key] = {"id": g["id"], "name": g.get("name"), "workflow": g.get("workflow"),
                            "verdict": list(verdict) if verdict else None}
            fresh_settled = True
        if verdict is None and kept:
            verdict = (kept["kind"], kept["why"])  # named once, while this computer still had its record
        if verdict is None:
            continue
        if not kept:
            data.setdefault("named", {})[str(g["id"])] = {"kind": verdict[0], "why": verdict[1], "run": j["start"]["run"],
                                                         "time": stamp(host.now())}
            if verdict[0] == "killed":  # R93: the limit it was killed under, kept; a later change never rewrites it
                data["named"][str(g["id"])]["limit"] = (mine.get("limits") or {}).get("MemoryMax")
            save_state(host, data)
            journal(host, "named", f"{repo} job {g['id']}: {verdict[0]} by {verdict[1]}")
        named[int(g["id"])] = g
        when = hms(dt.datetime.fromtimestamp(j["start"]["t"], dt.timezone.utc))
        which = stopped_job_words(g, j["start"]["run"], when)
        done = int(g["id"]) in (data.get("reruns") or [])
        again = (" It was run again once already." if done else
                 f" To run it again, once: {C0}status {repo} --rerun {g['id']}{C1}.")
        if verdict[0] == "refused":
            lines.append(("warn", f"{which} was refused before "
                                  f"its first step by this computer's guard: {verdict[1]}. No step of it ran here; "
                                  f"GitHub shows it as failed, not a failing test of yours.{again}"))
        elif verdict[0] == "killed":
            lim = ((data.get("named") or {}).get(str(g["id"])) or {}).get("limit")  # R93: as named, or no number
            lines.append(("warn", f"{which} was stopped by "
                                  f"this computer's memory limit{' (' + gb(int(lim)) + ')' if lim else ''}, not by your "
                                  "code failing; GitHub shows it as failed. The one way to change the limit: "
                                  f"{C0}setup {repo_word(repo)} --limits PROCESSORS,PERCENT{C1}, {LIMITS_WORDS}.{again}"))
        elif verdict[0] == "unread":
            lines.append(("warn", f"{which} failed, and {verdict[1]} came while it ran, so that may have cut it. Whether it did could not be read: "
                                  f"GitHub gave no notes on that job in {NOTES_TRIES} tries, and it is not asked again.{again}"))
        else:
            lines.append(("warn", f"{which} was cut by "
                                  f"{verdict[1]}, not a failing test of yours; GitHub shows it as failed.{again}"))
    if fresh_settled:
        fresh = load_state(host)  # never write back an older copy of what other steps saved meanwhile
        if repo in (fresh.get("runners") or {}):
            fresh["runners"][repo]["settled_jobs"] = settled
            fresh["runners"][repo]["notes_unread"] = tries
            save_state(host, fresh)
        mine["settled_jobs"], mine["notes_unread"] = settled, tries
    if here.get("late"):  # R266: said whether or not a job waits on it, so a late read is never silence
        lines.append(("warn", f"{'; '.join(here['late'])}: " + (
            "a job that ended since the last read is not judged now (whether a stop, a restart or a sleep cut it), "
            "and is read again at the next status or watch pass" if waiting else
            "no job waited on it; this computer's record is read again at the next status or watch pass")))
    if rerun is not None:
        lines.append(rerun_once(gh, host, repo, rerun, named, data))
    return lines


def our_leftover_holds(host: Host, pids: list[str]) -> list[str]:
    """R91: which of the runner user's processes are a job's sleep hold of ours: `systemd-inhibit` with our name, or
    the `sleep` it runs. Read from /proc (argv and parent), never by a pattern over every process."""
    def argv(pid: str) -> list[str]:
        return [x for x in (host.read(f"/proc/{pid}/cmdline") or "").split("\0") if x]
    def ppid(pid: str) -> str:
        st = host.read(f"/proc/{pid}/stat") or ""
        rest = words_of(st.rsplit(")", 1)[-1])
        return rest[1] if len(rest) > 1 else ""
    inhibitors = {p for p in pids if (a := argv(p)) and os.path.basename(a[0]) == "systemd-inhibit"
                  and "--who=Windstorm Repo Minions" in a}
    sleeps = {p for p in pids if argv(p)[:1] == ["sleep"] and ppid(p) in inhibitors}
    return sorted(inhibitors | sleeps, key=int)


def rerun_once(gh: GitHub, host: Host, repo: str, job_id: int, named: dict, data: dict) -> tuple[str, str]:
    if job_id not in named:
        return ("stop", f"job {job_id} is not one this computer cut or its limit stopped: nothing was run again")
    if job_id in (data.get("reruns") or []):
        return ("stop", f"job {job_id} was run again once already: it is not run a second time")
    if _LOCK["readonly"]:  # R208: nothing is asked of GitHub that the record cannot keep
        return ("stop", f"this tool's record is held by {_LOCK['held_by']}, so status could not keep that job "
                        f"{job_id} was run again (a job is run again once only): job {job_id} was not run again, and "
                        "GitHub was asked nothing. Your next step, once that command has ended (the watch's pass ends "
                        f"within 4 minutes): {cmd(f'status {repo} --rerun {job_id}')}")
    journal(host, "rerun", f"{repo} job {job_id}, on your word")
    s, d = gh.api("POST", f"repos/{repo}/actions/jobs/{job_id}/rerun")
    if s not in (200, 201, 204):
        did = "GitHub did not run" if s else "GitHub gave no clear answer to running"  # R377
        return ("stop", f"{did} job {job_id} again ({code_said(s, gh)}). "  # R231
                        + refused_words(gh, repo, s, d).replace("run the same command again",
                                                                cmd(f"status {repo} --rerun {job_id}")))
    data.setdefault("reruns", []).append(job_id)
    save_state(host, data)
    return ("ok", f"asked GitHub to run job '{named[job_id].get('name')}' again, once; it lands here when this computer "
                  "is free")



@where_set_up
@record_guard
def watch(host: Host | None = None, gh: GitHub | None = None, out=None) -> int:
    """G5.3: one pass, run by the timer every WATCH_EVERY_S; one journal line per pass, and the heartbeat."""
    host = host or Host()
    return watch_pass(host, gh or GitHub(host), Report(out))


def watch_pass(host: Host, gh: GitHub, rep: Report) -> int:
    """G5.3, G8.54: the pass itself, the same on each system but for what it reads of this computer."""
    data = load_state(host)
    runners = data.get("runners") or {}
    said, blind = [], {}
    for rp in sorted(runners):
        gh.why = ""
        words, why_blind = watch_one(gh, host, rp, data, rep)
        said.append(words)
        if why_blind:
            blind[rp] = why_blind
    starts = watch_starts(gh, host, data, blind, said)
    lift_after_restart(gh, host, data, rep)
    data = load_state(host)
    old = (data.get("watch") or {}).get("blind") or {}
    w = {"time": stamp(host.now()), "every_s": int((data.get("watch") or {}).get("every_s") or WATCH_EVERY_S),
         "slept_s": host.slept_s(),
         "awake_s": getattr(host, "awake_s", lambda: None)(), "boot": boot_id(host),  # R334: a clock set by hand moves neither
         **({"user": (data.get("watch") or {})["user"]} if (data.get("watch") or {}).get("user") else {}),  # R190
         # G5.19: each pass counted, so a pass is told from the one before it even in the same second
         "pass": int((data.get("watch") or {}).get("pass") or 0) + 1}
    if blind:  # G5.15: counted, kept with its reason, and said: a blind pass ends `failed`, never in silence
        w["blind"] = {rp: {"why": why, "passes": (old.get(rp) or {}).get("passes", 0) + 1,
                           "since": (old.get(rp) or {}).get("since") or stamp(host.now())} for rp, why in blind.items()}
        if any(login_refused(why) for why in blind.values()):  # R276
            step = login_step(host)  # R160: as this gh can take it
            for b in w["blind"].values():
                b["step"] = step
    if starts:
        w["starts"] = starts
    cost_weekly(host, data)
    gone = skill_folder_line(host, data)  # G6.12: said in the watch's own log when it changes
    w["skill_folder"] = gone[1] if gone else ""
    if w["skill_folder"] != ((data.get("watch") or {}).get("skill_folder") or ""):
        if gone:
            said.append(gone[1])
    was = (data.get("watch") or {}).get("set_up") or {}
    w["set_up"] = (set_up_found(*held_on_windows(host, data), was, host.now()) if host.system() == "Windows" else
                   watch_set_up(host, data, was, host.now())) if data.get("runners") else {}
    if w["set_up"] and w["set_up"] != was:
        said += [f"not as setup wrote it: {x}" for x in w["set_up"]["differ"]]
        said += [f"could not read {x}" for x in w["set_up"]["unread"]]
    data["watch"] = w
    save_state(host, data)
    why = write_holds(host, data)
    if why:
        said.append(why)
    journal(host, "watch", "; ".join(said) or "no runner of ours here")
    ask_on_the_board(host, gh)
    for rp, b in (w.get("blind") or {}).items():
        rep.stop(blind_words(rp, b, w["every_s"]))
    return rep.code()


BOARD_LANE = "windstorm-repo-minions"  # R348: our own lane on the person's Pit Board, never a session's
BOARD_TITLE = "Repo Minions: jobs for this computer are not taken"
BOARD_CHECK = "\u00e9\u2713"  # Pit Board's own two letters on Windows: they say whether words came whole


def pit_board(host: Host) -> list[str] | None:
    """R348: how the person's Pit Board is started, at the place its own setup gives it; None when it is not there."""
    home = os.environ.get("PITBOARD_HOME") or os.path.join(host.home(), ".pitboard")
    if host.system() == "Windows":  # its bin/pitboard is a sh script
        path = os.path.join(home, "pitboard", "launch.py")
        return [sys.executable, "-I", path] if host.there(path) is not False else None
    path = os.path.join(home, "bin", "pitboard")
    return [path] if host.there(path) is not False else None  # not told (None): its run then says why


def board_says(host: Host, board: list[str], verb: str, *argv: str, words: dict | None = None) -> tuple[int, list[dict], str]:
    """One Pit Board command in our lane: (its exit code, the asks it names, "") or (code, [], why) when it was not done:
    a command that failed names no asks either, so its "ok" is read first. The words of an ask go as arguments; on Windows
    Pit Board takes them on standard input alone, one "name: value" line each, under a check line of its own."""
    argv, words = [*board, verb, *argv, "--lane", BOARD_LANE, "--json"], words or {}
    if words and host.system() == "Windows":
        rc, out = host.run_in([*argv, "--words", "-"], "".join(f"{k}: {v}\n" for k, v in {"check": BOARD_CHECK, **words}.items()), timeout=20)
    else:
        rc, out = host.run([*argv, *(x for k, v in words.items() for x in ("--" + k, v))])
    try:
        d = json.loads(out)
        asks = [a for a in d["asks"] if isinstance(a, dict)]
        text = str(d.get("message") or "")
        rc = rc or (0 if d["ok"] is True else 1)
    except (ValueError, KeyError, TypeError):
        answered = code_words("pitboard", rc, out) + ("" if late(out) or not tail(out, 2) else f": {tail(out, 2)}")
        return rc or 1, [], answered if rc else "its answer was not one this tool knows: " + (tail(out, 2) or "empty")
    return rc, asks if rc == 0 else [], "" if rc == 0 else f"pitboard {verb} ended {rc}: {tail(text, 1)}"


def board_words(text: str, most: int = 1500) -> str:
    """A sentence of ours as Pit Board takes it: no mark, no backtick, no dollar sign; cut where it is very long."""
    sentence, *commands = render(text)  # one that needs its dollar signs (R397) is not shown without them
    text = plain(" ".join([sentence, *("(status prints this one)" if "$" in c else c for c in commands)]))[0].replace("$", "")
    return text if len(text) <= most else text[:most].rstrip(BLANKS) + " ... (status says the rest)"


def same_reason(why: str) -> str:
    """R348: an ask's reason without its times: only more time gone by is no other reason."""
    return re.sub(r"(\d+ h )?\d+ min", "", _OWN_TIME.sub("", _UTC_TIME.sub("", why)))


def ask_on_the_board(host: Host, gh: GitHub) -> None:
    """R348 (G5.46): a RED outcome that lasts becomes one ask on the person's Pit Board, and goes when it is GREEN. The
    outcome is status's own, read once in its window and not at each pass. Nothing is read where no Pit Board is."""
    board = pit_board(host)
    if board is None:
        return
    now = host.now()
    ask = load_state(host).get("ask") or {}
    read = parse_stamp(ask.get("read"))
    if read and 0 <= (now - read).total_seconds() < WAIT_WARN_S:
        return
    rep = Report(io.StringIO())
    status_read(host, gh, rep, None, shown=False)
    if rep.red is None:
        return  # no outcome was read: a setup cut part-way, or no runner here
    ask["read"] = stamp(now)
    if rep.outcome == EXIT_RED:
        ask = red_on_the_board(host, board, ask, rep.red, now)
    elif rep.outcome == EXIT_OK:
        ask = {"read": ask["read"], **ask_off(host, board, ask, f"the outcome is GREEN again, read {hms(now)}")}
    data = load_state(host)  # status_read saves too
    data["ask"] = ask
    save_state(host, data)


def red_on_the_board(host: Host, board: list[str], ask: dict, red: list[str], now: dt.datetime) -> dict:
    """R348: RED read now. Returns the ask as it is to be kept."""
    ask = {**{k: v for k, v in ask.items() if k != "failed"}, "since": ask.get("since") or ask["read"]}
    if ask.get("closed") or (now - parse_stamp(ask["since"])).total_seconds() < WAIT_WARN_S:
        return ask
    why = board_words("; ".join(red))
    same = same_reason(why)
    repos = ", ".join(sorted(load_state(host).get("runners") or {}))
    words = {"why": why, "stops": board_words(f"jobs of {repos} that ask for this computer", 200)}
    if not ask.get("uid"):  # ours may be there already: a pass cut after it was made, before it was written down
        rc, asks, why_not = board_says(host, board, "list", "--all")
        if why_not and rc != 3:  # 3: it knows no lane of ours yet, so no ask either
            return {**ask, "failed": why_not}
        for a in asks:  # any made since this RED began is its ask, an answered one too; an open one is ours whenever it was made
            if a.get("title") == BOARD_TITLE and a.get("uid") and (a.get("status") == "open" or str(a.get("asked_at")) >= ask["since"]):
                ask.update(uid=a["uid"], ask=a.get("ask"))
    if ask.get("uid"):
        rc, asks, why_not = board_says(host, board, "show", ask["uid"])
        if rc in (3, 4) or asks and asks[0].get("status") != "open":  # the person's own answer: not asked again for this RED
            own = board_words(str(asks[0].get("answer") or ""), 200) if asks else ""
            return {**ask, "closed": (asks[0].get("status") if asks else "taken away") + (f" ({own})" if own else "")}
        if not why_not and same != ask.get("same"):
            rc, asks, why_not = board_says(host, board, "update", ask["uid"], words=words)
        return {**ask, "failed": why_not} if why_not else {**ask, "same": same}
    step = "Run in your own terminal, and do what its first lines say: " + python_here(f"python3 -I {shell_word(tool_path())} status")
    rc, asks, why_not = board_says(host, board, "add", "--kind", "hand", "--severity", "blocking", words={
        "title": BOARD_TITLE, "yours": "other: your own computer and its runner", "step": board_words(step),
        "detail": f"Asked by the watch of Repo Minions, not by a session; it is taken back by itself once the jobs are taken. To answer it "
                  f"in a terminal, name its lane: --lane {BOARD_LANE}", **words})
    if why_not or not asks or not asks[0].get("uid"):
        return {**ask, "failed": why_not or "its answer named no ask"}
    return {**ask, "uid": asks[0]["uid"], "ask": asks[0].get("ask"), "same": same}


def ask_off(host: Host, board: list[str], ask: dict, reason: str) -> dict:
    """R348: takes our ask back, an answered one too. Returns what is still to be kept of it: nothing, or the ask a later
    read takes back."""
    if not ask.get("uid"):
        return {}
    rc, _, why_not = board_says(host, board, "withdraw", ask["uid"], words={"reason": reason})
    if rc in (0, 3, 4, 5):  # 5: closed already; 3, 4: it is not there
        return {}
    return {"uid": ask["uid"], "ask": ask.get("ask"), "failed": why_not}


def ask_off_with_the_last(host: Host, rep: Report) -> None:
    """R348: the last runner is gone and no watch reads any more: an ask of ours does not stay behind it."""
    data = load_state(host)
    ask = data.get("ask") or {}
    if not ask or data.get("runners"):
        return
    board = pit_board(host)
    left = ask_off(host, board, ask, "the runner it was about is uninstalled") if board else {}
    if left:
        rep.warn(f"the ask {ask.get('ask')} of this tool is still on your Pit Board, which did not take it back ({left['failed']}). Mark it "
                 f"done there, in the lane {BOARD_LANE}")
    data.pop("ask")
    save_state(host, data)


def ask_line(data: dict) -> list[tuple[str, str]]:
    """R348: status's line on the ask, where there is one to speak of."""
    ask = data.get("ask") or {}
    if ask.get("failed"):
        return [("warn", f"Pit Board did not take {'the end of ' if not ask.get('since') else ''}the ask about this RED: {ask['failed']}. "
                         f"The watch tries again within {minutes(WAIT_WARN_S)}")]
    if ask.get("closed"):
        return [("ok", f"the ask about this RED on your Pit Board ({ask.get('ask')}) is {ask['closed']}; it is not asked again while this RED lasts")]
    return [("ok", f"asked on your Pit Board as {ask.get('ask')}")] if ask.get("uid") else []


STARTS_EVERY = 6  # R361: whether GitHub starts the jobs is asked at every sixth pass, each half hour: two calls more


def watch_starts(gh: GitHub, host: Host, data: dict, blind: dict, said: list[str]) -> dict:
    """R361: whether GitHub started each repository's last finished run, in three answers, as status reads it (R333).
    Started: nothing is kept. Not started, or GitHub Actions turned off: kept with the time it was first read so. Not
    read: kept with the count of such reads, and what was read before it is not taken back. Between two reads the last
    answer stands. A repository the watch could not read at all, or read public, is not asked about."""
    w = data.get("watch") or {}
    kept = {rp: x for rp, x in (w.get("starts") or {}).items() if rp in (data.get("runners") or {})}
    if int(w.get("pass") or 0) % STARTS_EVERY:
        return kept
    now = stamp(host.now())
    for rp, mine in sorted((data.get("runners") or {}).items()):
        if rp in blind or mine.get("public_stop"):
            continue
        was, found = kept.get(rp) or {}, github_starts(gh, rp)
        stops = [text for kind, text in found if kind == "stop"]
        if stops:
            off = stops[0].startswith("GitHub Actions is turned off")
            if was.get("answer") != "stop":
                said.append(f"GitHub Actions is turned off for {rp}" if off else f"GitHub did not start the last finished run of {rp}")
                was = {"since": now}
            kept[rp] = {"answer": "stop", "since": was["since"], **({"off": True} if off else {})}
        elif not any(kind == "warn" for kind, _ in found):
            if was:
                said.append(f"whether GitHub starts the jobs of {rp} was read again: it does")
            kept.pop(rp, None)
        elif was.get("answer") != "stop":
            kept[rp] = {"answer": "unread", "since": was.get("since") or now, "reads": was.get("reads", 0) + 1}
    return kept


# R295 (family rule 82): what waits here for the person, for a program that tells them where nobody opens Claude Code.
# The form of the file is docs/HOLD-FILE.md, its writer scripts/hold.py, both the family's, the same bytes in each skill.
HOLDS_NAME = "repo-minions"
HOLD_SAYS = {  # cause (120 characters at most) and step (160): no name of a repository, a person or a computer in them
    "public": ("A runner is stopped: its repository was read as public", "In Claude Code on that computer, say: minions status"),
    "gone": ("GitHub no longer lists a runner of this computer, so its jobs wait",
             "In Claude Code on that computer, say: minions status. It names the repository to set up again"),
    "held": ("The jobs of a repository are held on this computer", "In Claude Code on that computer, say: minions status"),
    "stopped": ("A runner is stopped on this computer, so its jobs wait",
                "In Claude Code on that computer, say: minions status. It names the repository to set up again"),
    "blind": ("A repository could not be read on GitHub, so its jobs can fail here until it is read again",
              "In Claude Code on that computer, say: minions status"),
    "offline": ("GitHub shows a runner of this computer offline, so its jobs wait",
                "In Claude Code on that computer, say: minions status"),
    "unstarted": ("GitHub does not start the jobs of a repository",
                  "In Claude Code on that computer, say: minions status. It says whose matter it is"),
    "memory": ("A job is held at this computer's memory limit", "In Claude Code on that computer, say: minions status"),
    "set-up": ("Part of the setup for repository jobs was changed on this computer",
               "In Claude Code on that computer, say: minions doctor"),
    "record": ("The program that looks after repository jobs cannot read its own record, so it does nothing",
               "In Claude Code on that computer, say: minions status"),
    "lock": ("The program that looks after repository jobs waits for another of its commands to end",
             "In Claude Code on that computer, say: minions status"),
}


def hold_writer(host: Host):
    """The family's hold.py, from the folder this file is in, never by its name on a path. Raises where it is not there."""
    spec = importlib.util.spec_from_file_location("windstorm_hold", os.path.join(os.path.dirname(os.path.abspath(__file__)), "hold.py"))
    mod, was = importlib.util.module_from_spec(spec), sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = was
    mod.folder = host.holds_dir
    return mod


def hold_tag(repo: str) -> str:
    return hashlib.sha256(repo.encode("utf-8", "surrogatepass")).hexdigest()[:8]


def hold_files(host: Host, folder: str = "") -> list[str]:
    """The ids of the hold files that carry this skill's name; another skill's are never touched."""
    try:
        names = os.listdir(folder or host.holds_dir())
    except FileNotFoundError:
        return []
    return sorted(m.group(1) for m in (re.fullmatch(rf"{HOLDS_NAME}\.([a-z0-9-]+)\.json", n) for n in names) if m)


def write_holds(host: Host, data: dict | None, alone: str = "", words: str = "") -> str:
    """R295: one file for each thing that waits for the person, at the end of every pass of the watch, and the file that
    says the watch ran. A hold that is over goes; one whose part was not read this time stays as it is, unstamped.
    `alone` is the one kind that stands when the pass could not go on (data is None): the other files stay as they are.
    Returns what could not be done, or "": a hold file that cannot be written never fails a pass."""
    try:
        h = hold_writer(host)
        home_folder(host.holds_dir())  # made here, so that no folder mode is asked for on Windows (R343)
        now, want, unsure = host.now(), {}, set()
        w = (data or {}).get("watch") or {}
        every = int(w.get("every_s") or WATCH_EVERY_S)
        if data is None:
            want[alone] = words
        for rp, mine in sorted(((data or {}).get("runners") or {}).items()):
            found = runner_finding(host, data, rp, mine, now)
            if found and found[0] == "unread":
                unsure.add(hold_tag(rp))
            elif found:
                want[f"{found[0]}-{hold_tag(rp)}"] = found[2]
        s = w.get("set_up") or {}
        if s.get("differ"):
            want["set-up"] = "Not as setup wrote it: " + "; ".join(s["differ"])
        elif s.get("unread"):
            unsure.add("up")
        for ident, text in want.items():
            kind = ident if ident in HOLD_SAYS else ident.rsplit("-", 1)[0]
            h.hold(HOLDS_NAME, VERSION, ident, 1, *HOLD_SAYS[kind], every, "other", detail=textwrap.wrap(own_clock(plain(text)[0]), 118))
        for ident in hold_files(host) if data is not None else []:
            if ident != "ran" and ident not in want and ident.rsplit("-", 1)[-1] not in unsure:
                h.end(HOLDS_NAME, ident)
        h.ran(HOLDS_NAME, VERSION, every)
    except (OSError, ValueError, SyntaxError, AttributeError) as e:
        return f"what waits for you could not be written to {host.holds_dir()} ({type(e).__name__}: {e})"
    return ""


def take_holds_away(host: Host, rep: Report) -> None:
    """R295: uninstall takes this skill's own hold files, and then the two folders only where nothing else is in them. Row R398:
    where the record lies in another home folder than the account's own, the watch ran in the account's own and wrote its files
    there; they go too, unless a record of this tool stands there: then they are that one's."""
    folder_holds_away(host, rep, host.holds_dir())
    if moved_home(host)[0] == "another":
        own = host.own_home()[0]
        there, why = there_or_why(os.path.join(own, ".minions", "minions.json"))
        if there is False:
            folder_holds_away(host, rep, os.path.join(own, ".windstorm", "holds"))
        elif there is None:
            rep.warn(f"whether a record of this tool is in {own} could not be read ({why}), so its files in "
                     f"{os.path.join(own, '.windstorm', 'holds')} stay")


def folder_holds_away(host: Host, rep: Report, folder: str) -> None:
    try:
        names = [f"{HOLDS_NAME}.{ident}.json" for ident in hold_files(host, folder)]
        parts = [n for n in (os.listdir(folder) if os.path.isdir(folder) else [])  # one a killed pass left half written
                 if re.fullmatch(rf"{HOLDS_NAME}\.[a-z0-9-]+\.json\.[0-9]+\.tmp", n)]
        for n in names + parts:
            os.unlink(os.path.join(folder, n))
    except OSError as e:
        rep.warn(f"this tool's own files in {folder} could not be taken away ({e}): they are {HOLDS_NAME}.*.json, and yours to delete")
        try:
            if points_elsewhere(os.lstat(folder)):  # R383: Windows reads nothing through a link that an ordinary account made
                rep.ok(f"the folder {folder} stays: {LINK_STAYS}")
        except OSError:
            pass  # why it was not read stands in the line above
        return
    if names:
        rep.ok(f"this tool's {len(names)} file(s) in {folder} are taken away")
    gone = []
    # R383: each goes only empty and no link, and what stays is named with why
    for path, full in ((folder, "files that are not this tool's are in it"), (os.path.dirname(folder), "it is not empty, in it")):
        why = folder_away(path, full)
        if why == "":
            gone.append(path)
        elif why:
            rep.ok(f"the folder {path} stays: {why}")
    if gone:
        rep.ok(f"the folder{'s' if len(gone) > 1 else ''} {' and '.join(gone)}, empty, {'are' if len(gone) > 1 else 'is'} taken away")


LINK_STAYS = "it is a link, and this tool takes no link away"


def points_elsewhere(st: os.stat_result) -> bool:
    """R383: whether what lstat read is a link, a junction of Windows' too."""
    return stat.S_ISLNK(st.st_mode) or names_elsewhere(getattr(st, "st_file_attributes", 0), getattr(st, "st_reparse_tag", 0))


def folder_away(path: str, full: str) -> str | None:
    """R383 (family rule 82, LEAVING): takes the folder away with rmdir where it is empty and no link. Returns "" when it
    went, None where there is none, else why it stays: `full` with what is in it, by the first word of each name."""
    try:
        if points_elsewhere(os.lstat(path)):
            return LINK_STAYS
        inside = sorted({plain(n.split(".")[0] or n)[0] for n in os.listdir(path)})
        if not inside:
            os.rmdir(path)
            return ""
    except FileNotFoundError:
        return None
    except OSError as e:
        return f"it could not be read or taken away ({type(e).__name__}: {e.strerror})"
    more = f" and {len(inside) - LEFT_ON_SCREEN} more" if len(inside) > LEFT_ON_SCREEN else ""
    return f"{full}: {', '.join(inside[:LEFT_ON_SCREEN])}{more}"


def write_seen(host: Host, mine: dict, value: str) -> str:
    """G5.15: as you, into the folder setup made yours; the runner's hook reads it. Returns why it failed, or ""."""
    path = os.path.join(mine["seen"], os.path.basename(mine["folder"])) if mine.get("windows") else seen_path(mine["folder"])
    try:
        host.write_text(path, value + "\n")
    except OSError as e:
        return f"could not write {path}: {e}"
    return ""


def blind_words(repo: str, b: dict, every_s: int) -> str:
    held = b["passes"] >= SEEN_PASSES
    step = (f"in your own terminal, {b.get('step') or cmd('gh auth login --insecure-storage')} (run {C0}look {repo}{C1} first: "
            "it says where your login is now, and what that step keeps where, before you choose it); the next pass "
            "reads again by itself")
    way = ("nothing to do now: it comes back by itself at the time named; if it is spent again, something else logged "
           "in as this account uses it up" if "API limit" in b["why"] else
           step if login_refused(b["why"]) else  # R160, R276
           "check the repository's name and this login's access to it on GitHub; the next pass reads again by itself"
           if "HTTP 404" in b["why"] else
           "the reason is GitHub's answer named here; the next pass reads again by itself"
           if "GitHub answered HTTP" in b["why"] else
           "make gh reachable, then run setup again from a terminal where gh works (it finds gh's folder again)"
           if "could not be found" in b["why"] or "could not be started" in b["why"]  # R261
           or "could not be run" in b["why"] else
           "check this computer's network; the next pass reads again by itself")
    return (f"the watch could not read whether {repo} is still private, {b['passes']} pass(es) in a row since "
            f"{b['since']}: {b['why']}. "
            + (f"So the job hook here refuses each job of it before its first step {HOOK_CAVEAT}, until the watch "
               "reads the repository private again. " if held else
               f"After {SEEN_PASSES} such passes ({SEEN_PASSES * every_s // 60} minutes) the job hook here refuses its "
               f"jobs {HOOK_CAVEAT} until the watch reads it private again. ")
            + f"Your way out: {way}")


def watch_one(gh: GitHub, host: Host, repo: str, data: dict, rep: Report) -> tuple[str, str]:
    """One repository's pass: what to journal, and why the watch could not read it private ("" when it did)."""
    mine = data["runners"][repo]
    if mine.get("public_stop"):
        write_seen(host, mine, "public")  # G5.15: kept so until the person says it is private again
        ps = mine["public_stop"]
        if not ps.get("removed"):
            if not ps.get("labels_off", True):
                ps["labels_off"] = hold_runner(gh, host, repo, data, rep, PUBLIC_HOLD) is not None
            remove_public_runner(gh, host, repo, mine)
            save_state(host, data)
        return (f"{repo}: its jobs refused by the job hook here {HOOK_CAVEAT}, not private at {ps['time']}"
                + ("; our runner is off it on GitHub" if ps.get("removed") else "")), ""
    s, d = gh.api("GET", f"repos/{repo}")
    if s == 200 and d is not None and (d.get("private") is False or d.get("visibility") == "public"):
        write_seen(host, mine, "public")  # G5.15: the hook refuses at once (unless a job switched it off, R133)
        public_guard(gh, host, repo, data, rep)
        return f"{repo}: no longer private: every job of it refused by the job hook here {HOOK_CAVEAT}", ""
    why = ""
    if s == 200 and d is not None and d.get("private") is True:
        why = write_seen(host, mine, str(int(host.now().timestamp())))
    else:
        why = answer_named(0, gh) if answer_kind(s, gh) == "none" else gh.why or (  # R377: no answer: both causes, as elsewhere
            f"GitHub answers that {repo} is not there for this login (HTTP 404): it was renamed or deleted, or the login "
            "lost its access to it" if s == 404 else
            f"GitHub answered HTTP {s} for the repository: {answer_named(s, gh)}")  # R231
    s_r, r = read_runner(gh, repo, mine["name"])
    if r is not None and not r.get("busy") and not mine.get("windows"):  # G8.54: not read on Windows in this version
        name_cut_jobs(gh, host, repo, mine, data, None)  # named and kept now, while this computer has its record
    if r is None and s == 200 and s_r != 200:  # R353: a list not read is never a runner gone
        why = why or f"GitHub's list of {repo}'s runners could not be read ({code_said(s_r, gh)}): {answer_named(s_r, gh)}"
        return f"{repo}: whether GitHub lists {mine['name']} could not be read ({code_said(s_r, gh)})", why
    if r is None and s == 200:
        if not mine.get("gone_on_github"):
            gone_on_github(host, repo, data, rep)
        return f"{repo}: GitHub no longer lists {mine['name']}", why
    if r is None:
        return f"{repo}: GitHub not read ({code_said(s, gh)}){': ' + why if why else ''}", why
    offline_while_running(host, mine, r, data)
    settle_hold(host, repo, data, r)
    memory_held_pass(host, mine, data)
    return (f"{repo}: {r.get('status')}, {'busy' if r.get('busy') else 'not busy'}"
            + disk_pass(gh, host, repo, data, rep) + battery_pass(gh, host, repo, data, rep)), why


def memory_held_pass(host: Host, mine: dict, data: dict) -> None:
    """R87: a job held at our memory limit is not killed: the kernel slows it, and it can crawl until GitHub's own
    time limit while this computer is under memory pressure. The watch reads the slice's own files (no admin rights
    needed): the count of times it was held at its high mark rose since the last pass, and the job's tasks all
    stalled on memory for a real share of the last minute (or, without that file, its memory sits at the high mark).
    Written down pass by pass; `status` names it first once HELD_PASSES passes in a row found it."""
    try:
        worker = runner_pids(host, mine.get("folder") or "", "Runner.Worker")
    except PidsUnread:  # R167: nothing written down from a read that could not answer
        return
    ev = re.search(r"^high (\d+)$", host.read(MEMORY_EVENTS) or "", re.M)
    high = int(ev.group(1)) if ev else None
    before, mine["mem_high_count"] = mine.get("mem_high_count"), high
    full = re.search(r"^full avg10=[\d.]+ avg60=([\d.]+)", host.read(MEMORY_PRESSURE) or "", re.M)
    held = False
    if worker and high is not None and high > (before if isinstance(before, int) else 0):
        if full:
            held = float(full.group(1)) >= HELD_FULL_PCT
        else:
            cur, top = (host.read(MEMORY_CURRENT) or "").strip(BLANKS), (host.read(MEMORY_HIGH) or "").strip(BLANKS)
            held = cur.isdigit() and top.isdigit() and int(cur) >= 0.95 * int(top)
    if held:
        h = mine.get("memory_held") or {"since": stamp(host.now()), "passes": 0}
        h["passes"] += 1
        h["full_pct"] = float(full.group(1)) if full else None
        mine["memory_held"] = h
    else:
        mine.pop("memory_held", None)
    save_state(host, data)


def workflow_of_run(gh: GitHub, repo: str, run_id) -> str | None:
    """The workflow file a run came from (GitHub's own `path`), or None when it cannot be read."""
    s, d = gh.api("GET", f"repos/{repo}/actions/runs/{run_id}")
    path = (d or {}).get("path") if s == 200 else None
    return path.split("@")[0] if isinstance(path, str) and path else None


def stopped_job_words(g: dict, run_id, when: str) -> str:
    """G5.18 (R118): a stopped job is named by its workflow file and its own name as well as the run, the person's
    first question after a kill being "which of my jobs?"; when the workflow cannot be read, it says so."""
    if g.get("workflow"):
        return f"job '{g.get('name')}' of {g['workflow']} (run {run_id}, started {when})"
    return f"job '{g.get('name')}' (run {run_id}, started {when}; which workflow it came from could not be read)"


def memory_held_words(repo: str, mine: dict, recs: list[dict]) -> str:
    """R87: the job held at our memory limit, by name and run where this computer's record has it, and the two ways
    out that are the person's."""
    h = mine["memory_held"]
    run = next((j["start"] for j in reversed(recs) if j["end"] is None), None)
    what = f"job '{run['job']}' (run {run['run']})" if run else "the job running here"
    high = ((mine.get("limits") or {}).get("MemoryHigh") or "")
    limit = f" ({gb(int(high))})" if str(high).isdigit() else ""
    stall = f"; its tasks all stood still {h['full_pct']:.0f} % of the last minute" if h.get("full_pct") is not None else ""
    # G8.16, the owner's ruling (11-23): no install since jobs were kept out of swap reaches this state, so no command
    # here was run as printed; the line names the run's own page on GitHub, where its Cancel button is.
    cancel = (f"on GitHub, from the run's page: https://github.com/{repo}/actions/runs/{run['run']}" if run else
              "on GitHub, from the run's page")
    return (f"{what} has been held at this computer's memory limit for jobs{limit} since {h['since'][11:19]}Z, "
            f"{h['passes']} watch passes in a row: it needs more memory than jobs here may use, so it barely moves"
            f"{stall}, and it may go on like this until GitHub's own time limit. Your two ways out: cancel it "
            f"({cancel}), or give jobs more memory: {C0}setup {repo_word(repo)} --limits PROCESSORS,PERCENT{C1}, "
            f"{LIMITS_WORDS}")


def offline_while_running(host: Host, mine: dict, r: dict, data: dict) -> None:
    """G11.4 (R74): since when GitHub has shown our runner offline while its service runs here with no job process.
    The watch only writes it down (it has no admin rights and restarts nothing); `status` names it first."""
    if mine.get("windows"):
        active, worker, _, _ = windows_side(host, mine)
        if active == NOT_READ or worker is None:  # as below
            return
    else:
        rc, active = host.run(systemctl("is-active", mine.get("unit") or "none"))
        if late(active):  # R266: the service's state was not read: since when is kept, and nothing is begun or ended
            return
        worker = pids_or_unread(host, mine.get("folder") or "", "Runner.Worker")
    stuck = r.get("status") != "online" and active.strip(BLANKS) == "active" and not worker
    if stuck and not mine.get("offline_since"):
        mine["offline_since"] = stamp(host.now())
        mine["offline_slept_s"] = host.slept_s()  # R85: time asleep is not counted against it
        save_state(host, data)
    elif not stuck and mine.get("offline_since"):
        mine.pop("offline_since")
        mine.pop("offline_slept_s", None)
        save_state(host, data)


BATTERY_HOLD = "on battery"
PUBLIC_HOLD = "the repository being no longer private"


def battery_pass(gh: GitHub, host: Host, repo: str, data: dict, rep: Report) -> str:
    """G11.2 (R19): on battery our runner is held, by default; the hold lifts on mains power. The person switches it
    off by name (`resume <repo> --on-battery-too`). A runner held for another reason is left as it is."""
    mine = data["runners"][repo]
    src, held = power_source(host), mine.get("held_for")
    if held == BATTERY_HOLD and (src == "mains" or mine.get("jobs_on_battery")):
        if lift_hold(gh, host, repo, data, rep, tries=1):
            return "; the hold on battery lifted: " + ("on mains power" if src == "mains" else "jobs on battery, "
                                                                                              "by your word")
        return "; the hold on battery could not be lifted yet (the next pass tries again)"
    if src == "battery" and not held and not mine.get("jobs_on_battery"):
        if hold_runner(gh, host, repo, data, rep, BATTERY_HOLD) is None:
            return "; on battery: the hold could not be taken yet (the next pass tries again)"
        return "; held: on battery"
    return "; held on battery" if held == BATTERY_HOLD else ""


DISK_HOLD = "low disk"
DISK_LIFT_MARGIN = 1024 ** 3  # G4.3: lifted only at the floor plus this, so a disk near the floor does not flap


def disk_pass(gh: GitHub, host: Host, repo: str, data: dict, rep: Report) -> str:
    """G4.3 (P4): below the free-space floor our runner is held before the disk fills, and the hold lifts by itself
    once the space is back. Read as the person: the runner user's home is not opened, only its file system measured.
    A runner already held for another reason is left as it is."""
    mine = data["runners"][repo]
    u = host.disk_free(mine["root"] if mine.get("windows") else f"/home/{RUNNER_USER}")
    if u is None:
        return "; free space not read"
    free, held = u[0], mine.get("held_for")
    if free < DISK_FLOOR and not held:
        journal(host, "low disk", f"{repo}: {gb(free)} free for the work folders, under the {gb(DISK_FLOOR)} floor")
        if hold_runner(gh, host, repo, data, rep, DISK_HOLD) is None:
            return f"; {gb(free)} free, under the floor: the hold could not be taken yet (the next pass tries again)"
        return f"; held: {gb(free)} free, under the {gb(DISK_FLOOR)} floor"
    if held == DISK_HOLD and free >= DISK_FLOOR + DISK_LIFT_MARGIN:
        if lift_hold(gh, host, repo, data, rep, tries=1):
            return f"; the hold for low disk lifted: {gb(free)} free"
        return f"; {gb(free)} free again: the hold could not be lifted yet (the next pass tries again)"
    if held == DISK_HOLD:
        return f"; held for low disk: {gb(free)} free, lifted at {gb(DISK_FLOOR + DISK_LIFT_MARGIN)}"
    return ""


def public_guard(gh: GitHub, host: Host, repo: str, data: dict, rep: Report) -> None:
    """G5.4 (INV1): a repository no longer private. The hook refuses every job of it unless a job that ran here
    switched the hook off (R133: a gate a job can switch off is not a wall; the hold no job can touch is GitHub's
    side, here: labels off, then the runner deleted once idle) (the record says
    `public`, G5.15); here our labels come off when GitHub can be reached. The watch stops no service and kills no
    job: it runs as the person, with no admin rights (plan 2.0; a system timer has no sudo ticket)."""
    mine = data["runners"][repo]
    journal(host, "public", f"{repo} is no longer private")
    labels_off = hold_runner(gh, host, repo, data, rep, PUBLIC_HOLD) is not None
    mine["public_stop"] = {"time": stamp(host.now()), "labels_off": labels_off, "removed": False}
    remove_public_runner(gh, host, repo, mine)
    save_state(host, data)
    rep.stop(public_words(repo, mine["public_stop"], bool(mine.get("windows"))))


def remove_public_runner(gh: GitHub, host: Host, repo: str, mine: dict) -> None:
    """G5.4 (INV1): our runner taken off a repository no longer private, on GitHub's side, with the person's own
    rights, once no job runs on it. GitHub refuses while one does (HTTP 422, seen); once it is removed the runner stops
    its own service ("terminated error, stop the service, no retry needed", seen). Tried again each pass until done."""
    ps = mine["public_stop"]
    s, d = gh.api("GET", f"repos/{repo}/actions/runners?per_page=100")
    if s != 200:
        return  # GitHub not reached: only the hook, if no job switched it off, refuses meanwhile; next pass tries again
    r = next((x for x in (d or {}).get("runners", []) if x.get("name") == mine["name"]), None)
    if r is not None and r.get("busy"):
        return  # a job that began before the turn finishes (INV4); the next pass tries again
    if r is not None:
        journal(host, "remove on GitHub", f"{repo} {mine['name']}: the repository is no longer private")
        s, _ = gh.api("DELETE", f"repos/{repo}/actions/runners/{r['id']}")
        if s not in (204, 404):
            return
    ps["removed"] = True
    ps["removed_at"] = stamp(host.now())


def public_now(gh: GitHub, host: Host, repo: str, mine: dict) -> dict:
    """What `status` says of a repository no longer private is read now, never taken from the watch's last pass:
    GitHub's list of runners (an error answer can hide a change GitHub made, seen) and this computer's service."""
    ps = dict(mine["public_stop"])
    s, d = gh.api("GET", f"repos/{repo}/actions/runners?per_page=100")
    if s == 200:
        r = next((x for x in (d or {}).get("runners", []) if x.get("name") == mine["name"]), None)
        ps["removed"] = r is None
        ps["labels_off"] = r is None or sorted(x.get("name") for x in r.get("labels", [])) == [HELD_LABEL]
        ps["owed_idle"] = r is not None and not r.get("busy")
    else:
        ps["unread"] = f"GitHub not read now ({answer_told(s, gh)}): from the watch's pass"  # R231
    ps["service"] = computer_side(host, mine)[0]
    return ps


# R133 (rule 28, A GATE IS NOT KEPT BY THE ONE IT GATES): the start hook is named in the runner's .env, which the
# runner user (so any job) can rewrite; every line that leans on the hook says so.
HOOK_CAVEAT = "(unless a job that already ran here switched that hook off)"
WIN_NOT_SIGNED_IN = (f"Without that read the job hook here refuses each job {HOOK_CAVEAT}: one that comes while you are not signed in, after a "
                     f"restart say, waits about {HOLD_WAIT_S // 60} minutes here and then fails on GitHub; run it again there once you have signed in.")


def public_words(repo: str, ps: dict, windows: bool = False) -> str:
    return (f"{repo} is no longer private (read {ps['time']}): the job hook here refuses each job of it before its "
            f"first step {HOOK_CAVEAT}"
            + ("; our runner is off the repository on GitHub's side, so GitHub hands this computer no job of it"
               if ps.get("removed") else
               "; our runner is still on the repository on GitHub's side, with no job on it: the watch could not "
               "take it off yet (each pass tries again)" if ps.get("owed_idle") else
               "; our runner is taken off the repository on GitHub's side as soon as no job runs on it (each pass "
               "tries again)")
            + ("" if ps.get("labels_off", True) or ps.get("removed") else "; our labels could not be taken off yet")
            + (f" ({ps['unread']})" if ps.get("unread") else "")
            + (f"; its service here is {ps['service']}" + (" (a removed runner's listener can wait idle for a long "
               "while; GitHub hands it nothing, and setup stops it before registering again)"
               if ps["service"] == "active" and ps.get("removed") else "") if ps.get("service") else "")
            + f"; a job already running finishes. Once it is private again: {C0}{'uninstall ' + repo if windows else 'resume ' + repo + ' --private-again'}"
            f"{C1}, then {C0}setup {repo}{C1} registers the runner again")


def gone_on_github(host: Host, repo: str, data: dict, rep: Report) -> None:
    """G5.12: GitHub removed the runner and hands it no job. Its listener stops itself, or waits idle for a long while
    (both seen, no restart loop); the watch, which has no admin rights (G9.7), only reads the service and names it.
    `setup` again stops what still runs before it registers again."""
    mine = data["runners"][repo]
    if mine.get("windows"):
        active, worker, _, _ = windows_side(host, mine)
        if worker is None or worker:
            return  # as below
    else:
        if pids_or_unread(host, mine["folder"], "Runner.Worker"):
            return  # a job process still runs here (or could not be read, R167): named once it ends
        rc, active = host.run(systemctl("is-active", mine["unit"]))
    journal(host, "gone on GitHub", f"{repo} {mine['name']}: its service is {answer_or_words(active)}")
    mine["gone_on_github"] = stamp(host.now())
    save_state(host, data)
    rep.warn(gone_words(repo, mine))


def restarted_since(host: Host, rh: dict) -> bool:
    """G5.11, G8.60: whether this computer started anew after the hold was set: Linux by the number of its start, Windows by when
    it started; a start that was not read is none."""
    if host.system() != "Windows":
        return boot_id(host) != rh.get("boot_id")
    up, held = host.started_at(), parse_stamp(rh.get("time"))
    return bool(up and held and up > held)


def lift_after_restart(gh: GitHub, host: Host, data: dict, rep: Report) -> None:
    """G5.11: the restart hold lifts by itself once the computer has restarted and GitHub reads the runner online."""
    rh = data.get("restart_hold")
    if not rh or not restarted_since(host, rh):
        return
    left = []
    for rp in rh.get("repos", []):
        if rp in (data.get("runners") or {}):
            r = listed_runner(gh, rp, data["runners"][rp]["name"])
            if r and r.get("status") == "online":
                if not lift_hold(gh, host, rp, data, rep, tries=1):
                    left.append(rp)
            else:
                left.append(rp)
    if left:
        rh["repos"] = left
    else:
        data.pop("restart_hold", None)
        journal(host, "restart hold lifted", "every runner online again after the restart")
    save_state(host, data)


# R190: a value in a systemd unit is written as systemd's grammar takes ONE value:
# inside double quotes, with the percent sign (a specifier), the backslash and the double quote (C escapes) each in
# that grammar's own form; a control character (a line feed among them) has no such form here and is refused.
UNIT_USER_RE = r"[A-Za-z_][A-Za-z0-9_.-]{0,31}"


def systemd_quoted(value: str) -> str | None:
    """The value as one quoted word of a systemd unit's Environment= line, or None when it cannot be one."""
    if any(ord(c) < 0x20 or ord(c) == 0x7f for c in value):
        return None
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:  # a name that is not UTF-8 (surrogate escapes): systemd would not read it as itself
        return None
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def watch_values_refused(host: Host, path: str, nothing: str = "") -> str:
    """R190: why the watch's unit cannot carry the person's values whole ("" when it can), said before any write,
    as the whole stop line: what was read, that nothing was written, and the one next step."""
    nothing = nothing or nothing_changed(", on this computer or on GitHub")  # R274: read now, at the stop
    user, account = host.user(), host.account()
    if account is None:
        return (f"the name of this account (number {host.uid()}) could not be read from the user database, so the "
                f"watch's User= line cannot be checked. {nothing}. Run setup again once {C0}getent passwd "
                f"{host.uid()}{C1} answers with this account's line")
    if user != account:
        return (f"your login name reads {user!r} from this terminal (LOGNAME or USER), but this account is "
                f"{account!r}: the watch would run as another account. {nothing}. Run setup again from a fresh "
                "login, where the two are the same")
    if not re.fullmatch(UNIT_USER_RE, user):
        return (f"your login name {user!r} is not one that systemd's User= line takes as written. {nothing}. Run "
                "setup from an account whose name is letters, digits, '.', '_' and '-', starting with a letter or '_'")
    bad = [d for d in path.split(":") if d and systemd_quoted(d) is None]
    if bad:
        return (f"a folder on your PATH where the watch's programs are found, {bad[0]!r}, holds a character a "
                f"systemd unit cannot carry (a line feed or another control character). {nothing}. Put those "
                "programs on your PATH through a folder whose name has none, then run setup again")
    return ""


BUS = ("busctl", "--no-pager", "--json=short")  # G8.5: never a pager
BUS_WAIT_S = 10  # each bus call: a bus that never answers ends here and is "could not be read"
BUS_JSON_FROM = 240  # read in systemd's own NEWS ("CHANGES WITH 240": busctl's -j and --json=), not seen on a machine
SD = "org.freedesktop.systemd1"


def bus_unread(host: Host, why: str) -> str:
    """R190: why the bus answer could not be read, naming a systemd older than the one whose busctl gives JSON."""
    rc, out = host.run(systemctl("--version"))
    m = re.match(r"systemd (\d+)", str(out)) if rc == 0 else None
    if m and int(m.group(1)) < BUS_JSON_FROM:
        return (f"{why}; this computer's systemd is {m.group(1)}, and its busctl gives no JSON form, which this tool "
                f"reads from systemd {BUS_JSON_FROM} on")
    return why


def unit_parsed(host: Host, unit: str) -> tuple[dict | None, str]:
    """R190: what the manager PARSED of a unit, as its own answer over its bus gives it,
    word by word: the start line's words (ExecStart, a list of [path, words]), every Environment entry, User and
    WorkingDirectory. Never the line `systemctl show` prints, which joins words with spaces. (None, why) when that
    answer cannot be read."""
    rc, out = host.run([*BUS, "call", SD, "/org/freedesktop/systemd1", f"{SD}.Manager", "LoadUnit", "s", unit],
                       timeout=BUS_WAIT_S)
    try:
        obj = json.loads(str(out))["data"][0]  # R168: standard output alone
    except (ValueError, KeyError, IndexError, TypeError):
        return None, bus_unread(host, f"the manager's bus gave no unit object for {unit} "
                                      f"({answer_or_words(out) if rc else 'not its form'})")
    got = {}
    for prop in ("ExecStart", "Environment", "User", "WorkingDirectory"):
        rc, out = host.run([*BUS, "get-property", SD, obj, f"{SD}.Service", prop], timeout=BUS_WAIT_S)
        try:
            data = json.loads(str(out))["data"]
        except (ValueError, KeyError, TypeError):
            return None, bus_unread(host, f"the manager's bus gave no {prop} for {unit} "
                                          f"({answer_or_words(out) if rc else 'not its form'})")
        if prop == "ExecStart":
            if not isinstance(data, list) or not all(isinstance(e, list) and len(e) >= 2 for e in data):
                return None, f"the manager's bus gave {unit}'s ExecStart in a form this tool does not know"
            data = [[e[0], list(e[1])] for e in data]
        got[prop] = data
    return got, ""


def unit_differences(got: dict, meant: dict) -> tuple[list[str], list[str]]:
    """R190: (what differs in what this tool wrote, the person's own Environment entries by NAME). No value this tool
    did not write is in either, as a unit can carry a person's own setting (an address that holds a password): each
    difference names the key, the position and this tool's own word there, never what systemd holds instead."""
    differ, own = [], []
    for k, v in meant.items():
        g = got.get(k)
        if k == "ExecStart":
            path, words = v[0]
            if not (isinstance(g, list) and len(g) == 1):
                differ.append(f"its start line is not one line ({len(g) if isinstance(g, list) else 0} read; this tool "
                              "wrote one)")
            elif g[0][0] != path:
                differ.append(f"its start program is not the one this tool wrote ({path})")
            elif g[0][1] != words:
                gw = g[0][1]
                at = next((i for i, (a, b) in enumerate(zip(gw, words)) if a != b), min(len(gw), len(words)))
                differ.append(f"its start line differs at word {at + 1} of {len(words)} (this tool's word there: "
                              f"{words[at]})" if at < len(words) else
                              f"its start line has {len(gw)} words where this tool wrote {len(words)}")
        elif k == "Environment":
            by: dict = {}
            for e in (g if isinstance(g, list) else []):
                by.setdefault(e.split("=", 1)[0] if isinstance(e, str) and "=" in e else None, []).append(e)
            mine = {e.split("=", 1)[0]: e for e in v}
            for n, e in mine.items():
                have = by.get(n, [])
                if not have:
                    differ.append(f"its {n} entry is missing")
                elif len(have) > 1:
                    differ.append(f"it holds {len(have)} entries for {n} where this tool wrote one")
                elif have[0] != e:
                    differ.append(f"its {n} entry is not the value this tool wrote")
            own = sorted(n for n in by if n is not None and n not in mine)
            if None in by:
                own.append(f"{len(by[None])} entry(ies) with no name")
        elif g != v:
            differ.append(f"its {k} is not the one this tool wrote ({v})")
    return differ, own


def unit_as_meant(host: Host, unit: str, meant: dict) -> tuple[str, str, list[str]]:
    """R190: ("equal", "", own), ("differ", what differs, own) or ("unread", why, []): the unit as the manager parsed
    it, compared word for word with what this tool meant to write; own = the person's own entries, by name."""
    got, why = unit_parsed(host, unit)
    if got is None:
        return "unread", why, []
    differ, own = unit_differences(got, meant)
    return ("differ", "; ".join(differ), own) if differ else ("equal", "", own)


def unit_not_as_written(what: str, unit: str, why: str, after: str) -> str:
    """R190: the stop when a unit is not as this tool wrote it, with the step for when the same stop comes back. It carries no value of the person's, so the line can go into an issue as it is."""
    return (f"{what}, as systemd read it, is not what this tool wrote: {why}{after}. {C0}systemctl cat {unit}{C1} "
            "shows every file systemd read for it: take off a setting of yours there that changes it, and run the "
            f"same command again; if this line comes back the same, run {C0}{tool_cmd()} uninstall --all{C1} and open "
            "an issue with this line, which carries no value of yours")


def own_entries_line(unit: str, own: list[str]) -> str:
    """R190: the person's own Environment entries in one of our units: named by name only, theirs, left."""
    return (f"systemd holds in {unit}, beside what this tool wrote, setting(s) of your own for {', '.join(own)} "
            "(named here by name only): they are yours and left as they are, and what that unit runs sees them")


def units_written(host: Host, data: dict) -> list[tuple[str, dict | None]]:
    """Each unit setup wrote, with what it meant by it; None where the name for its User= is not known."""
    units = []
    if data.get("programs"):  # the name setup wrote into User=, or the account's by its number; never LOGNAME
        user = (data.get("watch") or {}).get("user") or host.account()
        units.append((f"{WATCH_UNIT}.service", watch_meant(user, path_for(data["programs"])) if user else None))
    for _, r in sorted((data.get("runners") or {}).items()):
        if (r or {}).get("unit") and r.get("folder"):
            units.append((r["unit"], runner_meant(r["folder"])))
    return units


def parsed_lines(host: Host, data: dict) -> list[tuple[str, str]]:
    """R190, for status: the watch's unit and each runner's unit as systemd parsed them, against what setup wrote.
    Three answers: read back word for word ("ok"), not as written ("stop", with the way off), not read ("warn"); and
    the person's own entries in them, by name ("warn")."""
    units = units_written(host, data)
    if not units:
        return []
    out, unread, differ = [], [], 0
    for unit, meant in units:
        if meant is None:  # no name to compare User= with: the third answer, never this terminal's LOGNAME
            unread.append(f"{unit} (the account name setup wrote is not in its record, and this account's name "
                          "could not be read by its number)")
            continue
        kind, why, own = unit_as_meant(host, unit, meant)
        if kind == "differ":
            differ += 1
            out.append(("stop", unit_not_as_written(unit, unit, why, "")))
        elif kind == "unread":
            unread.append(f"{unit} ({why})")
        if own:
            out.append(("warn", own_entries_line(unit, own)))
    if unread:
        out.append(("warn", f"what systemd made of {', '.join(unread)} could not be read, so this is not said to be as "
                            "setup wrote it; check that busctl answers, then status again"))
    if not differ and not unread:
        out.append(("ok", f"the units of this tool read back word for word as systemd holds them ({len(units)})"))
    return out


def watch_meant(user: str, path: str) -> dict:
    words = WATCH_START.split(" ")
    return {"ExecStart": [[words[0], words]], "Environment": [f"PATH={path}"] if path else [], "User": user}


def runner_meant(folder: str) -> dict:
    return {"ExecStart": [[f"{folder}/runsvc.sh", [f"{folder}/runsvc.sh"]]], "Environment": [], "User": RUNNER_USER,
            "WorkingDirectory": folder}


def watch_units(user: str, every_s: int, path: str = "") -> tuple[str, str]:
    """G5.3: a system timer whose service runs as the person (User=), not a user timer: a user timer runs only while
    the person is logged in, unless lingering is turned on for their whole account, which changes more of their
    computer than this skill needs. Runs the tool's root-owned copy."""
    svc = ("# Windstorm Repo Minions: the watch (G5.3), run by minions-watch.timer as you.\n"
           "[Unit]\nDescription=Windstorm Repo Minions watch\nWants=network-online.target\n"
           "After=network-online.target\n\n"
           f"[Service]\nType=oneshot\nUser={user}\n"
           + (f"Environment={systemd_quoted('PATH=' + path)}\n" if path else "")  # R190: one value, whole
           + f"ExecStart={WATCH_START}\nNice=10\nTimeoutStartSec={WATCH_PASS_S}s\n")  # R147: -I, as every start of the tool
    tmr = ("# Windstorm Repo Minions: the watch's schedule (G5.3).\n"
           f"[Unit]\nDescription=Windstorm Repo Minions watch, every {every_s // 60} minutes\n\n"
           f"[Timer]\nOnBootSec={FIRST_PASS_S // 60}min\nOnUnitActiveSec={every_s}s\nAccuracySec=30s\n\n"
           "[Install]\nWantedBy=timers.target\n")
    return svc, tmr


def pass_state(host: Host) -> str:
    """R208: "ended" when systemd says the watch's service is not starting or stopping;
    otherwise what it says, or "could not be read"."""
    rc, out = host.run(systemctl("show", "-p", "ActiveState", "--value", f"{WATCH_UNIT}.service"))
    word = str(out).strip(BLANKS)
    if rc != 0 or not word:
        return "could not be read"
    return "ended" if word in ("inactive", "failed", "active") else f"systemd says {word}"


def install_watch(host: Host, rep: Report, every_s: int = WATCH_EVERY_S, src: str | None = None,
                  repo: str | None = None) -> bool:
    """G5.3: the watch's units and the tool's copy it runs, read back. G8.9: the programs it runs, resolved now with
    your PATH and given to its unit; then one real pass, read back (G5.15), before setup says ok."""
    src = src or os.path.abspath(__file__)
    names = sorted(PROGRAMS) if host.system() == "Linux" else sorted(set(PROGRAMS) | DARWIN_ONLY)
    found, missing = resolve_programs(host, names)
    if [m for m in ("gh", "systemctl", "sudo") if m in missing]:
        rep.stop("the watch needs " + ", ".join(m for m in ("gh", "systemctl", "sudo") if m in missing)
                 + ", and this terminal's PATH does not find it: nothing of the watch was written. Install it so this terminal finds it, then run the same command again")
        return False
    why = watch_values_refused(host, path_for(found), "Nothing of the watch was written")  # R190: before its first write
    if why:
        rep.stop(why)
        return False
    journal(host, "write", f"{TOOL_COPY}, {HOLD_COPY}, /etc/systemd/system/{WATCH_UNIT}.service and .timer")
    sudo(host, ["install", "-d", "-o", "root", "-g", "root", "-m", "0755", HOOKS_ROOT])
    beside = os.path.join(os.path.dirname(src), "hold.py")
    rc, out = sudo(host, ["install", "-o", "root", "-g", "root", "-m", "0644", beside, HOLD_COPY])  # R295: first, so
    if rc == 0:  # the tool's copy never stands there without the file it loads
        rc, out = sudo(host, ["install", "-o", "root", "-g", "root", "-m", "0755", src, TOOL_COPY])
    if rc != 0:
        rep.stop(f"could not copy the tool for the watch: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
        return False
    svc, tmr = watch_units(host.user(), every_s, path_for(found))
    for path, text in ((f"/etc/systemd/system/{WATCH_UNIT}.service", svc),
                       (f"/etc/systemd/system/{WATCH_UNIT}.timer", tmr)):
        rc, out = root_file(host, path, text)
        if rc != 0:
            rep.stop(f"could not write {path}: {tail(out)}. Settle what it says, then run the same command again: what was done is read back, never done twice")
            return False
    journal(host, "systemctl daemon-reload")
    sudo(host, systemctl("daemon-reload"))
    # R190: what systemd parsed of the watch's unit, word for word, before its timer is turned on
    parsed, why, own = unit_as_meant(host, f"{WATCH_UNIT}.service", watch_meant(host.user(), path_for(found)))
    if parsed == "differ":
        rep.stop(unit_not_as_written("the watch's unit", f"{WATCH_UNIT}.service", why, "; its timer was not turned on"))
        return False
    if own:
        rep.warn(own_entries_line(f"{WATCH_UNIT}.service", own))
    argv = systemctl("enable", "--now", f"{WATCH_UNIT}.timer")
    journal(host, " ".join(argv))
    sudo(host, argv)
    rc, active = host.run(systemctl("is-active", f"{WATCH_UNIT}.timer"))
    if late(active):  # R266: the timer was turned on; one that gave no answer is never "not active", and the watch
        # goes on to be recorded, so what setup turned on is never left unknown
        rep.warn(late_words("the watch's timer was turned on; systemctl, asked whether it is active,", active,
                            "so that was not read back. Doctor reads it back"))
    elif active.strip(BLANKS) != "active":
        rep.stop(f"the watch's timer is not active ({answer_or_words(active)}). Settle what it says, then run the same command again: what was done is read back, never done twice")
        return False
    data = load_state(host)
    data["watch"] = dict(data.get("watch") or {}, every_s=every_s, user=host.user())  # R190: as User= has it
    data["programs"] = found
    if os.path.abspath(src) != TOOL_COPY:  # G6.12, R161: where the skill came from, never a plugin's version folder
        data["skill_from"] = skill_from(src)
        data.pop("skill_folder", None)
    save_state(host, data)
    if parsed == "unread":
        rep.warn(f"what systemd made of the watch's unit could not be read ({why}), so this tool does not say the "
                 "watch is set up as written; status reads it again")
    else:
        rep.ok(f"the watch runs every {every_s // 60} minutes as you (a system timer; its unit read back word for "
               f"word as systemd holds it); status says when it last ran. The programs it runs by name are found "
               f"where this terminal finds them (gh: {found['gh']})")
    if repo is None:
        return True
    # G5.15: one real pass now, as the timer runs it, and what it read, read back.
    before = (load_state(host).get("watch") or {}).get("pass")  # G5.19: the count, never the time to the second
    journal(host, "the watch's first pass")
    for _ in range(2):
        lock_hand(host)  # R297: the pass takes the lock itself; this command keeps its turn and writes nothing
        sudo(host, systemctl("start", f"{WATCH_UNIT}.service"), timeout=WATCH_PASS_S + 60)
        state = pass_state(host)
        if state != "ended":  # R208: nothing is written while the pass may still write
            rep.stop(f"the watch's first pass has not been read to have ended ({state}), so this command writes nothing "
                     f"more: it may still be writing in this tool's record. Read {C0}journalctl -u "
                     f"{WATCH_UNIT}.service{C1}; the pass ends by itself within {WATCH_PASS_S // 60} minutes, and then "
                     "the same command again finishes")
            return False
        why = lock_back(host)
        again = "Your next step, if you want this tool here again: run the same command again"
        if why == LOCK_GONE:
            rep.stop(f"this tool's folder, {host.state_dir()}, was removed while the watch's first pass ran: another "
                     f"command of this tool ran meanwhile ({C0}uninstall --all{C1} removes it), so nothing more was made "
                     f"here. {again}")
            return False
        if not why and repo not in (load_state(host).get("runners") or {}):
            rep.stop(f"this tool's record no longer holds {repo}'s runner here: another command of this tool ran "
                     f"meanwhile ({C0}uninstall {repo}{C1} takes it off), so nothing more was made here. {again}")
            return False
        if why:
            rep.stop(f"this tool's lock could not be taken back after the watch's first pass ({why}), so this command "
                     "writes nothing more. Your next step: let that end, then run the same command again")
            return False
        if not held_after(host, "the watch's first pass"):
            break  # a pass the timer started as it was turned on found the lock held: started once more
    w = load_state(host).get("watch") or {}
    b = (w.get("blind") or {}).get(repo)
    seen = (host.read(seen_path(load_state(host)["runners"][repo]["folder"])) or "").strip(BLANKS)
    if w.get("pass") in (None, before):
        rep.stop(f"the watch's first pass wrote nothing: read {C0}journalctl -u {WATCH_UNIT}.service{C1}")
        return False
    if b or not seen.isdigit():
        rep.stop("the watch's first pass could not read whether the repository is private: "
                 + (b["why"] if b else "its record was not written") + ". The job hook here takes no job of it "
                 f"{HOOK_CAVEAT} until the watch can")
        return False
    rep.ok(f"the watch's first pass ran now, as the timer runs it, and read {repo} private (read back); the job "
           f"hook here lets a job run only while the watch has read that in the last {SEEN_PASSES * every_s // 60} "
           f"minutes {HOOK_CAVEAT}")
    return True


def reregister(gh: GitHub, host: Host, repo: str, data: dict, rep: Report) -> bool:
    """G5.12: `setup` again for a runner GitHub removed: registered again in place, its folders and labels kept."""
    mine = data["runners"][repo]
    folder = mine["folder"]
    try:
        worker = runner_pids(host, folder, "Runner.Worker")
    except PidsUnread as e:
        rep.wait(f"whether a job process of {mine['name']} runs here could not be read ({e}); nothing is changed. "
                 f"Next: {C0}setup {repo}{C1} again")
        return False
    if worker:
        rep.wait(f"a job process of {mine['name']} still runs here; nothing is changed. Next: {C0}setup {repo}{C1} again "
                 "once it has ended")
        return False
    # A removed runner's listener can keep running, idle, long after GitHub dropped it (13 minutes and more, seen):
    # it is stopped and read back before the new registration, or the old process keeps the service and the new
    # registration never connects (seen). GitHub hands a removed runner no job, so nothing is cut.
    if not stop_runner(host, mine["unit"], folder, rep, drained=True, repo=repo):
        return False
    journal(host, "re-register", f"{repo} {mine['name']} in {folder}")
    as_runner(host, ["rm", "-f", f"{folder}/.runner", f"{folder}/.credentials", f"{folder}/.credentials_rsaparams"])
    if not register(gh, host, repo, folder, mine["name"], mine["labels"], rep):
        return False
    if not lock_credentials(host, folder, rep):
        return False
    for argv in (systemctl("enable", mine["unit"]), systemctl("start", mine["unit"])):
        journal(host, " ".join(argv))
        sudo(host, argv)
    for k in ("gone_on_github", *HOLD_KEYS):
        mine.pop(k, None)
    save_state(host, data)
    rep.ok(f"registered again in place: {mine['name']}, its folders and labels kept")
    return both_sides(gh, host, repo, mine["name"], mine["unit"], mine["labels"], rep)


# --------------------------------------------------------------------------------------------------------- G3 move

MOVE_BRANCH_PREFIX = "minions-move-"
VERIFY_WAIT_S = 600


def size_rank(label: str) -> int:
    names = [x[0] for x in reversed(SIZE_RULES)]  # small, medium, large
    return names.index(label) if label in names else -1


def cores_asked(labels: list[str]) -> int | None:
    """GitHub's larger runners carry the core count in the label (ubuntu-latest-8-cores, ubuntu-22.04-16core)."""
    for x in labels:
        m = re.search(r"(\d+)[-_]?cores?\b", x)
        if m:
            return int(m.group(1))
    return None


def include_key(path: str, job_id) -> str:
    """The word --include-job takes for one job: the workflow file's own name (never its path), a colon, the job's id."""
    return f"{os.path.basename(path)}:{job_id}"


def no_command_word(text: str) -> bool:
    """R200: True when no command this tool prints may carry the text: a character of ODD_CATEGORIES (rule 31 (vi)),
    or a backtick or a dollar sign before a parenthesis (rule 31 (iv): no printed line carries one, quoted or not)."""
    return odd(text) or "`" in text or "$(" in text


def include_step(repo: str | None, path: str, job_id) -> str | None:
    """R193: the one step that moves one publishing job, for look's line and the move page alike (move reads the same
    key). None where no command may carry its name (R200); include_unnamable says what is left then. R200: the word is
    joined to the option by an equals sign, so a file name that begins with a dash is the option's value, never an
    option of its own (with a space, argparse stops on it: "expected one argument")."""
    which = include_key(path, job_id)
    return None if no_command_word(which) else f"move {repo_word(repo)} --include-job={shell_word(which)}"


def include_unnamable(path: str, job_id, look_again: str, shown=lambda v: v) -> str:
    """R193: where no command can name a publishing job, the words look and the move page both say, with look's own
    step (marked as each place marks a command) at the end. R200: the page passes md_value as `shown`, so the name
    stays in its code span; the terminal's render shows it changed in the sentence."""
    f = no_command_word(os.path.basename(path))
    which = include_key(path, job_id)
    why = ("holds a character a line breaks on or a terminal acts on, or that cannot be seen, so no command can name "
           "it and it cannot be typed on one line" if odd(which) else
           "holds a backtick or a dollar sign before a parenthesis, which no command this tool prints carries")
    return (f"the name of its {'workflow file' if f else 'job'} ({shown(which)}) {why}: rename the {'file' if f else 'job'} "
            f"on GitHub to a name without it, then run {look_again} again")


def plan_job(path: str, triggers: dict, job: dict, system: str, machine: str, our_labels: list[str],
             include: set[str]) -> tuple[str, str, list[str] | None]:
    """One job: ("move", words, new labels) | ("left", reason, None) | ("publish", reason, None) | ("here", ...)."""
    ro = job["runs_on"]
    if isinstance(ro, list) and ro and set(ro) <= set(our_labels):
        return "here", f"already asks for {', '.join(ro)}", None
    kind, words = judge_job(job, system)
    if kind != "ok":
        if kind == "stay":
            return "left", words, None
        return "left", words.replace("; can move here", ""), None
    labels = [x.lower() for x in ro]
    gpu = [x for x in ro if "gpu" in x.lower()]  # R278: the labels that ask for it are named; which ones do is R277's
    if gpu:
        return "left", f"asks for a GPU ({', '.join(gpu)})", None
    arm = [x for x in ro if re.search(r"-arm(64)?\b", x.lower())]  # R279: the ARM labels are named
    if arm and ARCH.get(machine, machine) != "arm64":
        return "left", f"asks for an ARM machine ({', '.join(arm)}); this computer is {machine}", None
    publish = []
    if triggers.get("tag_push"):
        publish.append("its workflow starts on a pushed tag")
    if "release" in triggers.get("events", ()):
        publish.append("its workflow starts on a release")
    if job["environment"]:
        publish.append("it deploys to an environment")
    publish += job["publishes"]
    sec = sorted(s for s in job["secrets"] if PUBLISH_SECRET.search(s))
    if sec:
        publish.append("it holds a publishing secret (" + ", ".join(sec) + ")")
    if publish and include_key(path, job["id"]) not in include:
        return "publish", "; ".join(publish), None
    new = [our_label(system)]
    cores = cores_asked(labels)
    if cores and cores > 2:
        need = size_label({"cores": cores, "mem": 10 ** 15})
        have = next((x for x in our_labels if size_rank(x) >= 0), "minions-small")
        if size_rank(have) < size_rank(need):
            cl = next(x for x in ro if re.search(r"(\d+)[-_]?cores?\b", x.lower()))  # R279: the label cores_asked read
            return "left", f"asks for {cores} cores ({cl}); this computer's runner is {have}", None
        if need != "minions-small":
            new.append(need)
    assert "self-hosted" not in new
    why = "with your word for this job (--include-job), " if publish else ""
    return "move", f"{why}{', '.join(ro)} -> [{', '.join(new)}]", new


def edit_runs_on(text: str, edits: list[tuple[tuple[int, int], list[str]]]) -> str:
    """Change only the runs-on lines, by line: indent, trailing comment and every other line stay as they were."""
    lines = yaml_lines(text, True)
    for (start, end), labels in sorted(edits, reverse=True):
        raw = lines[start]
        nl = raw[len(raw.rstrip("\r\n")):]
        body = raw.rstrip("\r\n")
        code = strip_comment(body)
        comment = body[len(code):] if "#" in body[len(code):] else ""
        indent = code[:len(code) - len(code.lstrip(" "))]
        value = "[" + ", ".join(labels) + "]"
        assert "self-hosted" not in value
        lines[start:end] = [f"{indent}runs-on: {value}{comment}{nl}"]
    return "".join(lines)


def read_workflow_files(gh: GitHub, repo: str, ref: str | None, rep: Report,
                        not_text: dict[str, str] | None = None) -> list[tuple[str, str]] | None:
    """The workflow files and their text. A file GitHub would not give is a stop; one whose content is not text, or
    whose content GitHub's answer does not carry (rule 6), is left out and put in not_text with why (NOT_TEXT_IS or
    NOT_GIVEN_IS), or whose text holds a character readers of YAML do not agree is a line end (NOT_ONE_READING_IS),
    or whose jobs cannot be told apart line by line or has no plain jobs key (NOT_JOBS_READ_IS, NOT_JOBS_KEY_IS,
    R202), for the caller to name in its own words (rule 31 (vi)), and the others go on."""
    q = f"?ref={ref}" if ref else ""
    s, d = gh.api("GET", f"repos/{repo}/contents/.github/workflows{q}")
    if s == 404:
        return []
    if s != 200 or not isinstance(d, list):
        rep.stop(f"could not list the workflows ({'GitHub answered ' if s else ''}{code_said(s, gh)}); nothing is changed. "
                 + github_next(s, repo, gh=gh))  # R231
        return None
    files = []
    for f in d:
        if not f.get("name", "").endswith((".yml", ".yaml")):
            continue
        fs, fd = gh.api("GET", f"repos/{repo}/contents/{f['path']}{q}")
        text, why = workflow_text(fd)
        if fs == 200 and text is None:
            if not_text is not None:
                not_text[f["path"]] = why
            continue
        if fs != 200:
            rep.stop(f"{f['path']}: could not read it ({'GitHub answered ' if fs else ''}{code_said(fs, gh)}); nothing is changed. "
                     + github_next(fs, repo, gh=gh))  # R231
            return None
        files.append((f["path"], text))
    return files


def our_runner_online(gh: GitHub, host: Host, repo: str, rep: Report) -> dict | None:
    mine = (load_state(host).get("runners") or {}).get(repo)
    if not mine:
        rep.stop(f"no runner of ours serves {repo} on this computer: run {C0}setup {repo}{C1} first")
        return None
    s, d = gh.api("GET", f"repos/{repo}/actions/runners?per_page=100")
    if s != 200:  # R353: not read is not "not listed"
        rep.stop(f"whether our runner {mine['name']} is online for {repo} could not be read ({code_said(s, gh)}): no job is moved. "
                 + github_next(s, repo, gh=gh))
        return None
    listed = [r for r in (d or {}).get("runners", []) if r.get("name") == mine["name"]]
    if not listed or listed[0].get("status") != "online":
        seen = listed[0].get("status") if listed else "not listed"
        rep.stop(f"GitHub says our runner {mine['name']} is {seen}: no job is moved to a runner that is not there. "
                 + (f"{C0}status{C1} names the step that brings it back: take it first" if mine.get("windows") else
                    f"Run {C0}setup {repo}{C1} (or doctor) first"))
        return None
    rep.ok(f"our runner {mine['name']} is online for {repo}")
    return mine


MOVE_PR = {"prefix": MOVE_BRANCH_PREFIX, "title": "Run these jobs on your own computer",
           "message": "Run these jobs on your own computer (Windstorm Repo Minions)\n\nOnly runs-on lines change."}


def refused_words(gh: GitHub, repo: str, s: int, d) -> str:
    """R230: GitHub's answer to a write by what it was: for a 422 GitHub's own words, else github_next's."""
    if s != 422:
        return github_next(s, repo, gh=gh)
    own = d.get("message") if isinstance(d, dict) else None
    own = own.rstrip(". ") if isinstance(own, str) else ""  # GitHub's sentence may end with its own full stop
    return (f"GitHub's own answer: {own or 'none was given'}. Running it again changes "
            "nothing: what that answer names must change first")


def pushed_words(gh: GitHub, host: Host, repo: str, s: int, d) -> str:
    """R230: GitHub did not take a branch with a workflow file. The limit first; then the cause that is read: the
    login's scopes (a workflow file needs `workflow`); otherwise what GitHub's answer was."""
    unread = ""
    if not spent(gh, s) and s in (403, 404, 422):
        scopes = token_scopes(host)
        if scopes is not None and "workflow" not in scopes:
            return ("a workflow file needs GitHub's workflow permission, which your login does not have (its scopes, "
                    f"read now). Adding it is your step: read {GH_SCOPE_DOCS}; then run the same command again")
        if scopes is None:
            unread = " (this login's scopes could not be read; a workflow file needs the workflow permission)"
    return refused_words(gh, repo, s, d) + unread


def open_move_pr(gh: GitHub, host: Host, repo: str, base: str, changed: dict[str, str], body: str,
                 rep: Report, kind: dict | None = None) -> dict | None:
    """G3.1 (and G6.2's put-back): one branch made through the API, one commit, one pull request. Nothing of the
    person's is checked out."""
    kind = kind or MOVE_PR
    s, ref = gh.api("GET", f"repos/{repo}/git/ref/heads/{base}")
    head_sha = ((ref or {}).get("object") or {}).get("sha") if s == 200 else None
    s2, com = gh.api("GET", f"repos/{repo}/git/commits/{head_sha}") if head_sha else (0, None)
    base_tree = ((com or {}).get("tree") or {}).get("sha") if s2 == 200 else None
    if not base_tree:
        bad = s if s != 200 else (s2 if head_sha else 200)  # R231: the answer that stopped it, named
        rep.stop(f"could not read the tip of {base} ({code_said(bad, gh)}). " + github_next(bad, repo, gh=gh))
        return None
    entries = []
    for path, text in sorted(changed.items()):
        bs, blob = gh.api("POST", f"repos/{repo}/git/blobs", {"content": text, "encoding": "utf-8"})
        if bs != 201:
            rep.stop(f"{refused(bs)} the changed {path} ({code_said(bs, gh)}). " + refused_words(gh, repo, bs, blob))  # R231
            return None
        entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    ts, tree = gh.api("POST", f"repos/{repo}/git/trees", {"base_tree": base_tree, "tree": entries})
    cs, commit = gh.api("POST", f"repos/{repo}/git/commits", {
        "message": kind["message"], "tree": (tree or {}).get("sha"), "parents": [head_sha]}) if ts == 201 else (ts, None)
    if cs != 201:
        rep.stop(f"{refused(cs)} the commit ({code_said(cs, gh)}). "  # R231
                 + refused_words(gh, repo, cs, commit if ts == 201 else tree))
        return None
    branch = kind["prefix"] + secrets.token_hex(4)
    journal(host, "move-branch", f"{repo} {branch}")
    rs, rd = gh.api("POST", f"repos/{repo}/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
    if rs != 201:
        rep.stop((f"GitHub did not take the branch {branch} ({code_said(rs, gh)}): " if 400 <= rs < 500 else
                  f"GitHub gave no clear answer to the branch {branch} ({code_said(rs, gh)}), so it may be in the repository: look "
                  "at its branches on GitHub, and delete it there if it is in them. ")
                 + pushed_words(gh, host, repo, rs, rd))
        return None
    journal(host, "move-pr", f"{repo} {branch}")
    ps, pr = gh.api("POST", f"repos/{repo}/pulls", {
        "title": kind["title"], "head": branch, "base": base, "body": body})
    if ps != 201:
        said_, why = code_said(ps, gh), refused_words(gh, repo, ps, pr)  # before the DELETE: its own answer is not this one
        gh.api("DELETE", f"repos/{repo}/git/refs/heads/{branch}")
        gone = read_back_gone(gh, host, f"repos/{repo}/git/ref/heads/{branch}")  # R230: asked, read back, said as read
        left = (f"the branch {branch} was deleted again, read back gone" if gone else
                f"the branch {branch} is still in the repository: delete it on GitHub by hand" if gone is False else
                f"whether the branch {branch} is gone could not be read: look at the repository's branches on GitHub, "
                "and delete it there if it is in them")
        words = (f"GitHub refused the pull request ({said_}); " if 400 <= ps < 500 else
                 f"GitHub gave no clear answer to the pull request ({said_}); ") + f"{left}. {why}"
        rep.stop(words)
        return None
    return {"number": pr["number"], "url": pr.get("html_url"), "branch": branch}


def move_lines(s: dict) -> list[str]:
    """move's block as a list: one source for the agent's block and the pull request's own words (G7.17)."""
    lines = _Lines()
    before_move_words(s, lines)
    return list(lines)


def md_value(value: str) -> str:
    """R200: a value this tool did not write (a workflow file's path, a job's id), as the page shows it: in its own
    code span, shown changed by the terminal's own function (plain), so nothing in it ends the span."""
    return f"`{plain(value)[0]}`"


def md_job(p: str, j: str, rest: str) -> str:
    """R200: one list line of the page: the file and the job each in its span, and the terminal's note where either
    was shown changed."""
    return f"- {md_value(p)} job {md_value(j)}: {rest}" + (f" {SHOWN_CHANGED}" if plain(p)[1] or plain(j)[1] else "")


# Row R396: the page stands on GitHub, so its steps name the script and never where it lies on this computer (a path can
# hold a person's name); typed as they stand they reach no other program, on any system.
PAGE_STEPS = ("Steps on this page that begin with `minions.py` are for your agent. In a terminal of your own, put python3 -I "
              "(on Windows the Python you have) and the path of `minions.py` in front.")


def pr_body(moved: list, left: list, publish: list, here: list, first: list[str] | None = None,
            repo: str | None = None, unread: dict[str, str] | None = None, label: str = "minions") -> str:
    # G7.17 (R116): the page the person reads when they decide carries move's lines, word for word, above all else.
    out = (["## Before you merge", ""] + [f"- {x}" for x in first] + [""]) if first else []
    out += ["This pull request changes only `runs-on` lines, so these jobs run on your own computer's runner "
           f"(labels `{label}`). Nothing else in your workflows changes. The tool that opened it never merges it: "
           "you do.", "", "## Moved"]
    out += [md_job(p, j, w) for p, j, w in moved]
    cannot = [x for x in left if not x[2].startswith(NOT_OURS)]
    theirs = [x for x in left if x[2].startswith(NOT_OURS)]
    if cannot:
        out += ["", "## Left as they are (they cannot run on this computer)"]
        out += [md_job(p, j, w) for p, j, w in cannot]
    if theirs:
        out += ["", "## Left as they are (they ask for a runner that is not ours)"]
        out += [md_job(p, j, w) for p, j, w in theirs]
    if publish:
        out += ["", "## Left as they are (they publish or deploy)",
                "Each needs your word for that one job before it moves: the step under it moves that one job."]
        out += [md_job(p, j, f"{w}; " + (f"to move it: `minions.py {step}`" if step else
                                         include_unnamable(p, j, f"`minions.py look {repo_word(repo)}`", md_value)))
                for p, j, w in publish for step in (include_step(repo, p, j),)]
    if here:
        out += ["", "## Already on your computer"]
        out += [md_job(p, j, w) for p, j, w in here]
    if unread:  # R202: a file this run did not read is named on the page too, with why, never left out in silence
        out += ["", "## Not read (left as they are)"]
        out += [f"- {md_value(p)}: {why}, so this tool neither reads nor changes it; it stays as it is. "
                f"{unread_step(why)}, then run `minions.py look {repo_word(repo)}` and `minions.py move {repo_word(repo)}` again to move its "
                "jobs" + (f" {SHOWN_CHANGED}" if plain(p)[1] else "") for p, why in sorted(unread.items())]
    out += ["", f"After you merge it, `minions.py move {repo_word(repo)} --verify` sees one real run of each moved workflow finish on your "
            "computer. Until then nothing is called moved.", "", PAGE_STEPS]
    return "\n".join(md_line(x) for x in out) + "\n"


MD_CHANGED = ("(shown changed: a name in this line that this tool did not write held a character a line breaks on "
              "or a terminal acts on, or that cannot be seen, printed here as ?)")


def md_line(line: str) -> str:
    """Rule 31 (vi), Markdown's side (2026-11-24): a line of the pull request's body stays one line;
    a character of ODD_CATEGORIES in it is shown changed, and the line says so."""
    out = "".join("?" if unicodedata.category(c) in ODD_CATEGORIES else c for c in line)
    return out if out == line else f"{out} {MD_CHANGED}"


@record_guard
def move(repo: str, verify: bool = False, include: list[str] | None = None, host: Host | None = None,
         gh: GitHub | None = None, out=None, wait_s: int = VERIFY_WAIT_S, poll_s: float = 10) -> int:
    host = host or Host()
    gh = gh or GitHub(host)
    rep = Report(out)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        rep.stop(f"not a repository name: {repo!r} (write owner/name)")
        return rep.code()
    if moved_home_stop(host, rep):  # R398
        return rep.code()
    if verify:
        move_verify(gh, host, repo, rep, wait_s, poll_s)
        return rep.code()
    entry = check_fresh_look(host, repo, rep)
    if entry is None:
        return rep.code()
    mine = our_runner_online(gh, host, repo, rep)
    if mine is None:
        return rep.code()
    last = (load_state(host).get("moves") or {}).get(repo)
    if last and not last.get("merged"):
        s, pr = gh.api("GET", f"repos/{repo}/pulls/{last['pr']}")
        if s == 200 and pr.get("state") == "open":
            rep.need(f"pull request #{last['pr']} is still open ({pr.get('html_url')}): merge it yourself, then "
                     f"run {C0}move {repo} --verify{C1}; no second one is opened")
            return rep.code()
        if s not in (200, 404):  # R353: it may still be open
            rep.stop(f"whether pull request #{last['pr']} is still open could not be read ({code_said(s, gh)}), so no second one is "
                     "opened. " + github_next(s, repo, gh=gh))
            return rep.code()
    s, d = gh.api("GET", f"repos/{repo}")
    base = (d or {}).get("default_branch") if s == 200 else None
    if not base:
        rep.stop(f"could not read {repo} ({code_said(s, gh)}). " + github_next(s, repo, gh=gh))  # R231
        return rep.code()
    not_text: dict[str, str] = {}
    files = read_workflow_files(gh, repo, None, rep, not_text)
    if files is None:
        return rep.code()
    for path, why in sorted(not_text.items()):
        rep.warn(f"{path}: {why}, so this tool neither reads nor changes it; it stays as it is. {unread_step(why)}, "
                 f"then run look and move again to move its jobs")
    survey_ = entry.get("survey") or {}
    system, machine = survey_.get("system") or host.system(), survey_.get("machine") or host.machine()
    inc = set(include or [])
    # R197: a word of --include-job that matches no job's key is never passed in silence. It stops here, before the
    # first write (no branch, no pull request), naming each such word, with the one step: look prints each job's step.
    # A word that names a job that would move anyway is matched and says nothing; no other option gains a check.
    keys = {include_key(path, job["id"]) for path, text in files for job in read_workflow(text)}
    unmatched = [w for w in dict.fromkeys(include or []) if w not in keys]
    if unmatched:
        # R197 (the maintainer, 2026-11-25): a word whose file part is the own name of a file this run left unread is
        # not known to match no job (an error is never an absence), and the stop says so for that word
        unread = {os.path.basename(p) for p in not_text}
        unknown = [w for w in unmatched if ":" in w and w.split(":", 1)[0] in unread]
        none = [w for w in unmatched if w not in unknown]
        listed = lambda ws: ", ".join(w or "an empty word" for w in ws)
        parts = []
        if none:
            n = len(none)
            parts.append(f"{n} word{'s' if n > 1 else ''} given {'match' if n > 1 else 'matches'} no job of {repo} "
                         f"({listed(none)})")
        if unknown:
            n = len(unknown)
            parts.append(f"{n} word{'s' if n > 1 else ''} given {'name' if n > 1 else 'names'} a workflow file this "
                         f"run could not read ({listed(unknown)}), so whether {'they name' if n > 1 else 'it names'} "
                         "a job there is not known (the line above for that file says why, and its step)")
        rep.stop("--include-job: " + "; and ".join(parts) + ", so nothing was changed and no pull request was "
                 "opened. A word is a workflow file's own name (never its path), a colon and the job's id; look "
                 f"prints the exact step for each job that moves only with your word: {C0}look {repo_word(repo)}{C1}")
        return rep.code()
    moved, left, publish, here, changed, plan = [], [], [], [], {}, {}
    for path, text in files:
        triggers = read_triggers(text)
        edits = []
        jobs = read_workflow(text)
        if not jobs:  # R203: what look says of it, never passed in silence; it was read, so not among the unread
            rep.warn(f"{path}: no job read")
        for job in jobs:
            kind, words, labels = plan_job(path, triggers, job, system, machine, mine["labels"], inc)
            row = (path, job["id"], words)
            {"move": moved, "left": left, "publish": publish, "here": here}[kind].append(row)
            if kind == "move":
                edits.append((job["runs_on_at"], labels))
                start, end = job["runs_on_at"]
                plan.setdefault(path, []).append({"id": job["id"], "name": job["name"] or job["id"],
                                                  "runs_on": "".join(yaml_lines(text, True)[start:end])})
            (rep.ok if kind in ("move", "here") else rep.warn)(
                f"{path} job {job['id']}: " + {"move": "moves, ", "left": "stays: ", "publish": "stays, it "
                                                "publishes or deploys: ", "here": ""}[kind] + words)
        if edits:
            changed[path] = edit_runs_on(text, edits)
    if not moved:
        rep.ok("no job can move to this computer now; nothing was changed")
        return rep.code()
    pr = open_move_pr(gh, host, repo, base, changed, pr_body(moved, left, publish, here, move_lines(survey_), repo, not_text,
                                                              our_label(system)), rep)
    if pr is None:
        return rep.code()
    data = load_state(host)
    data.setdefault("moves", {})[repo] = {"pr": pr["number"], "branch": pr["branch"], "files": plan, "base": base,
                                          "time": host.now().strftime("%Y-%m-%dT%H:%M:%SZ")}
    save_state(host, data)
    rep.ok(f"pull request #{pr['number']} opened: {len(moved)} job(s) to move, {len(left) + len(publish)} left "
           "as they are and named in it")
    before_move_words(survey_, rep)  # G7.14: its own block, the last thing before the merge it asks for
    rep.need(f"read and merge pull request #{pr['number']} yourself ({pr['url']}); this tool never merges. Then "
             f"run {C0}move {repo} --verify{C1}")
    return rep.code()


def run_jobs_matching(jobs: list[dict], wanted: dict) -> list[dict]:
    names = {wanted["id"], wanted["name"]}
    return [j for j in jobs if j.get("name") in names or any(j.get("name", "").startswith(n + " (") for n in names)]


def move_verify(gh: GitHub, host: Host, repo: str, rep: Report, wait_s: int, poll_s: float) -> None:
    """G3.6: "moved" only after one real run of each moved workflow finished on a runner of ours."""
    data = load_state(host)
    mv = (data.get("moves") or {}).get(repo)
    mine = (data.get("runners") or {}).get(repo)
    if not mv or not mine:
        rep.stop(f"no move of {repo} is written down on this computer: run {C0}move {repo}{C1} first")
        return
    s, pr = gh.api("GET", f"repos/{repo}/pulls/{mv['pr']}")
    if s != 200:
        rep.stop(f"could not read pull request #{mv['pr']} ({code_said(s, gh)}). " + github_next(s, repo, gh=gh))  # R231
        return
    if not pr.get("merged_at"):
        if pr.get("state") == "closed":
            rep.stop(f"pull request #{mv['pr']} was closed without a merge: nothing moved. Run {C0}move {repo}{C1} again "
                     "if you want a new one")
        else:
            rep.need(f"pull request #{mv['pr']} is not merged yet ({pr.get('html_url')}): merge it yourself first")
        return
    merged_at = pr["merged_at"]
    rep.ok(f"pull request #{mv['pr']} was merged at {merged_at}")
    not_text: dict[str, str] = {}
    read = read_workflow_files(gh, repo, mv.get("base"), rep, not_text)
    if read is None:
        return
    files = dict(read)
    all_ok = True
    elsewhere: set[str] = set()  # G3.7: other computers of ours that ran a moved job
    listed: dict | None = None
    for path, wanted_jobs in sorted(mv["files"].items()):
        if path in not_text:
            rep.stop(f"{path}: now {not_text[path]}, so whether its moved jobs ran on a computer of yours cannot be "
                     f"read, and they are not called moved. {unread_step(not_text[path])}, then run "
                     f"{C0}move {repo} --verify{C1} again")
            all_ok = False
            continue
        text = files.get(path, "")
        run = find_run(gh, host, repo, path, mv.get("base"), merged_at, read_triggers(text), rep, wait_s, poll_s)
        if run is None:
            all_ok = False
            continue
        js, jobs, part, why = jobs_of(gh, repo, run["id"])
        if jobs is None:  # R235: not read is not "not in run N"
            rep.stop(f"{path}: {jobs_unread(gh, repo, run['id'], js)}. Its moved jobs are not called moved")
            all_ok = False
            continue
        if part:  # R235: a job not among those read can be among the rest: never "not in run N"
            rep.stop(f"{path}: {part} jobs of run {run['id']} were read ({why}), so they "
                     "were not read whole: a moved job can be among the rest, and this workflow's jobs are not all "
                     "called moved. Running it again reads the same part; look at the run's own page on GitHub: "
                     f"https://github.com/{repo}/actions/runs/{run['id']}")
            all_ok = False
        for w in wanted_jobs:
            got = run_jobs_matching(jobs, w)
            if not got and part:
                continue
            if not got:
                rep.warn(f"{path} job {w['id']}: not in run {run['id']} (it may be skipped by a condition)")
                all_ok = False
                continue
            for j in got:
                labels = [x.lower() for x in j.get("labels") or []]
                where = j.get("runner_name") or "no runner"
                whose = "this computer"
                ours_ = bool(set(labels) & set(OUR_LABELS.values()))  # G8.61: either kind of computer of theirs
                if where != mine["name"] and ours_ and j.get("runner_group_name") != "GitHub Actions":
                    if listed is None:
                        listed = runners_by_name(gh, repo)
                    kind = runner_of_ours(listed, where)
                    if kind is None:  # G3.7: the third answer, said as such
                        rep.stop(f"{path} job {w['id']} ran on {where}, a runner GitHub does not list for {repo} now, "
                                 "so this tool cannot tell whether it is one of yours: it is not called moved. Run the "
                                 "same command again after the next run of that workflow")
                        all_ok = False
                        continue
                    if kind:
                        whose = "another computer of yours with this tool's runner"
                        elsewhere.add(where)
                if whose == "this computer" and (where != mine["name"] or not ours_):
                    rep.stop(f"{path} job {w['id']} ran on {where} (labels {', '.join(labels) or 'none'}), not on a "
                             f"runner of ours: it did not move. Check that job's runs-on, then run the same command again")
                    all_ok = False
                elif j.get("conclusion") == "success":
                    rep.ok(f"moved: {path} job {w['id']} ran on {where} ({whose}) and succeeded (run {run['id']})")
                else:
                    rep.warn(f"moved: {path} job {w['id']} ran on {where} ({whose}) and ended {j.get('conclusion')}: "
                             f"that is the job's own result; its log is at {j.get('html_url')}")
    if rep.waiting and not rep.stopped:
        # R76: a run that waits on our runner while GitHub shows it offline is said as that, with the one command
        # that starts it; "after the next push" would send the person to make a push the run does not need.
        s, d = gh.api("GET", f"repos/{repo}/actions/runners?per_page=100")
        listed = [r for r in ((d or {}).get("runners", []) if s == 200 else []) if r.get("name") == mine["name"]]
        seen = (listed[0].get("status") if listed else "not listed") if s == 200 else None
        if seen and seen != "online":
            rep.wait(f"on our runner {mine['name']}: GitHub shows it {seen}, so the moved jobs wait for it; nothing is "
                     f"called moved before one has run here. Next: {C0}resume {repo}{C1}, then {C0}move {repo} --verify{C1} again")
        else:
            rep.wait(f"for one finished run of each moved workflow of {repo}; this tool reads only the runs GitHub "
                     f"lists for the branch {mv.get('base')}, and a run a pull request starts from a branch of another "
                     "name is not among them, so nothing is called moved before one listed there has finished. "
                     f"Next: {C0}move {repo} --verify{C1} again once each has run there (what starts each is named "
                     "above)")
        return
    if all_ok and not rep.stopped:
        data = load_state(host)
        data["moves"][repo].update(merged=merged_at, verified=host.now().strftime("%Y-%m-%dT%H:%M:%SZ"))
        save_state(host, data)
        if elsewhere:
            rep.ok(f"moved: every moved job of {repo} ran on a computer of yours with this tool's runner (here, or "
                   f"{', '.join(sorted(elsewhere))})")
        else:
            rep.ok(f"moved: every moved job of {repo} ran on this computer")


def runners_by_name(gh: GitHub, repo: str) -> dict | None:
    """The repository's self-hosted runners by name, with their label names; None when GitHub's list cannot be read."""
    s, d = gh.api("GET", f"repos/{repo}/actions/runners?per_page=100")
    if s != 200:
        return None
    return {r.get("name"): {x.get("name", "").lower() for x in r.get("labels") or []} for r in (d or {}).get("runners", [])}


def runner_of_ours(listed: dict | None, name: str) -> bool | None:
    """G3.7 (R114): True for a runner this tool registered (listed for the repository with only our labels: `minions`
    or `minions-windows`, and `minions-<size>`, none of GitHub's defaults, as setup registers it); False for a runner that is not ours;
    None when it cannot be told (the list unread, or the runner no longer listed)."""
    if listed is None or name not in listed:
        return None
    labels = listed[name]
    return bool(labels & set(OUR_LABELS.values())) and all(x == "minions" or x.startswith("minions-") for x in labels)


def find_run(gh: GitHub, host: Host, repo: str, path: str, base: str, merged_at: str, triggers: dict, rep: Report,
             wait_s: int, poll_s: float) -> dict | None:
    """G3.6 (R224): verify only reads; it starts nothing on GitHub, ever. Every moved workflow's runs list is read
    before anything is said of it, and has three answers: a run, no run, or not read (said with GitHub's status, never
    as no run). A finished run since the merge is taken, whoever started it; a run listed and not finished is watched
    until the deadline, whatever started it. Only where none is listed and no push starts the workflow is the line
    that the merge started none said, at once. The list read is the one GitHub keeps for the base branch, so a run a
    pull request starts from a branch of another name is not in it (R225, filed)."""
    wf = os.path.basename(path)
    runs_path = f"repos/{repo}/actions/workflows/{wf}/runs?branch={base}&per_page=20"
    events = sorted(triggers["events"])
    starts = f"it starts on: {', '.join(events) or 'no event this tool could read'}" + (
        ("; you can start it yourself" if events == ["workflow_dispatch"] else "; you can also start it yourself")
        + ", on its page under the repository's Actions tab" if "workflow_dispatch" in triggers["events"] else "")
    reads = (f"This tool starts no run, and it reads only the runs GitHub lists for the branch {base}: a run a pull "
             "request starts from a branch of another name is not among them. Nothing is called moved before one "
             "listed there has finished")
    deadline = (host.now() + dt.timedelta(seconds=wait_s)).strftime("%H:%MZ")
    left, first = wait_s, True
    while True:
        s, d = gh.api("GET", runs_path)
        if s != 200:
            rep.stop(f"{path}: its runs could not be read ({code_said(s, gh)}), so whether one ran since the merge is not known; "
                     "it is not called moved. " + github_next(s, repo, f"run {C0}move {repo} --verify{C1} again", gh=gh))
            return None
        runs = sorted((r for r in (d or {}).get("workflow_runs", []) if r.get("created_at", "") >= merged_at),
                      key=lambda r: r["created_at"])
        done = [r for r in runs if r.get("status") == "completed"]
        if done:
            return done[0]
        if first:
            first = False
            if not runs and "push" not in triggers["events"]:
                rep.wait(f"{path}: no run of it since the merge is listed, and no push starts it, so the merge started "
                         f"none here to wait for ({starts}). {reads}")
                return None
            if runs:
                rep.ok(f"{path}: watching its run since the merge (run {runs[0]['id']}, {runs[0].get('status')}) "
                       f"until it finishes, until {deadline} at the latest; this tool starts no run")
            else:
                rep.ok(f"{path}: watching for the run the merge started to appear and finish, until {deadline} at "
                       "the latest; this tool starts no run")
        if gh.limited():  # G8.14: never poll into a spent limit
            rep.wait(f"{path}: {gh.why}. Run {C0}move {repo} --verify{C1} again after that time")
            return None
        if left <= 0:
            break
        host.sleep(poll_s)
        left -= poll_s
    if runs:
        rep.wait(f"{path}: its run since the merge was still {runs[0].get('status')} at the deadline ({deadline}). "
                 f"{reads}")
    else:
        rep.wait(f"{path}: no run since the merge by the deadline ({deadline}); {starts}. {reads}")
    return None


# ------------------------------------------------------------------------------------------------------------- look

# ---------------------------------------------------------------------------------------------------------- G6 uninstall

PUT_BACK_PREFIX = "minions-put-back-"
PUT_BACK_PR = {"prefix": PUT_BACK_PREFIX, "title": "Run these jobs where they ran before",
               "message": "Put runs-on back as it was before Windstorm Repo Minions moved it\n\n"
                          "Only runs-on lines change."}
RUNNERS_HOME = f"/home/{RUNNER_USER}/runners/"


LATE_TESTS: dict[str, str] = {}  # R267: path -> the words of root_test's last read of it, where it ran out of time


def test_why(path: str, other: str = "") -> str:
    """R267: why root_test could not read a path: its program did not answer in time, or `other`, the caller's words."""
    return LATE_TESTS.get(path) or other


def root_test(host: Host, path: str) -> bool | None:
    """Read as root: the runner user's home is closed to the person (G2.2), so the person's own checks cannot see in.
    None when it could not be read (no admin rights open in this terminal): a third answer, never a no (R71)."""
    # R128 (rule 28): a path in the runner user's home is read as the runner user, so a link a job planted there
    # leads nowhere root can see; root's own folders are read as root.
    LATE_TESTS.pop(path, None)  # R267: set again below when a test of this path gives no answer in time

    def heard(rc, out):
        if late(out):
            LATE_TESTS[path] = said(out)
        return marked_answer(rc, out)
    how = as_runner if path.startswith(f"/home/{RUNNER_USER}/") else sudo
    # R167 (rule 6): the answer is the test's OWN mark, never sudo's exit or words. sudo can write a warning and still
    # run the command (seen: "sudo: unable to resolve host NAME: ...", on a computer whose name does not resolve, with
    # the test's exit passed on), and its own refusal is an exit 1 with words; neither is taken for the test's answer.
    # No mark, or both: could not be read.
    if how is as_runner and runner_gone(host):
        # R167 (FAULT 2, rule 7): nothing is tried as a user that is gone. Its home itself is root's to read (a
        # folder in /home, which a job cannot replace): where it is not there, nothing in it is; where it is, what is
        # inside is not read by root (rule 28): could not be read, and named with the home
        home = heard(*sudo(host, marked_test(f"/home/{RUNNER_USER}")))
        return False if home is False else None
    got = heard(*how(host, marked_test(path)))
    if got is None and how is as_runner:
        # R167 (seen, a stock Ubuntu 24.04 with the runner user removed by hand): sudo cannot run anything as a user
        # that is gone ("sudo: unknown user"), so every read in its home was "could not be read" and counted as there,
        # and uninstall stopped at its folder on every run. The home itself is root's to read (a folder in /home, which
        # a job cannot replace): where it is not there, nothing in it is.
        home = heard(*sudo(host, marked_test(f"/home/{RUNNER_USER}")))
        return False if home is False else None
    return got


def marked_answer(rc: int, out: str) -> bool | None:
    """R167: the marked test's own answer: there, not there, or None (no mark, both, or an exit other than 0)."""
    marks = {x.strip(BLANKS) for x in lines_of(out)} & {TEST_THERE, TEST_NOT_THERE}
    if rc != 0 or len(marks) != 1:
        return None
    return TEST_THERE in marks


CLOSED_HERE = "admin rights are not open in this terminal"


def in_words(why: str) -> str:
    return f" ({why})" if why else ""


def code_words(program: str, rc: int, out, words: str | None = None) -> str:
    """R267: a program's exit code (and, where given, its words), or, where it gave none in time, the words for that:
    never "answered code 127"."""
    if late(out):
        return said(out)
    return f"{program} answered code {rc}" + ("" if words is None else f": {words or 'nothing'}")


TEST_THERE, TEST_NOT_THERE = "minions-test: there", "minions-test: not there"
TEST_SH = f'if test -e "$1"; then echo "{TEST_THERE}"; else echo "{TEST_NOT_THERE}"; fi'


def marked_test(path: str) -> list[str]:
    """R167: `test -e PATH`, run by sh with the path as its one argument (never in the script's text), printing its
    own mark for each answer."""
    return ["sh", "-c", TEST_SH, "sh", path]


LEFT_ON_SCREEN = 5  # R136: what stayed in one folder, named on the screen up to this many; the whole list goes to the record


def known_folders(host: Host, rep: Report | None = None) -> list[str]:
    """R136: every runner folder this tool unpacked on this computer: the state's runners and each "unpack" line of its
    journal, the journal as it is and as kept in the person's record. The exact names of what it wrote in its own
    folders come from these (read once a run: the journal moves to the record before the last step)."""
    if rep is not None and getattr(rep, "folders", None) is not None:
        return rep.folders
    found, refused = set(), []
    for r in (load_state(host).get("runners") or {}).values():
        f = str((r or {}).get("folder") or "")
        if f and runner_folder_shaped(f):
            found.add(f)
        elif f:
            refused.append((state_path(host), f))
    for path in (os.path.join(host.state_dir(), "journal.log"), os.path.join(host.record_dir(), "journal.log")):
        for line in lines_of(host.read(path) or ""):
            w = line.split(" ", 2)
            if len(w) == 3 and w[1] == "unpack":
                f = w[2].strip(BLANKS)
                if runner_folder_shaped(f):
                    found.add(f)
                elif (path, f) not in refused:
                    refused.append((path, f))  # R136 (item 4): named, and nothing by its name is deleted
    out = sorted(found)
    if rep is not None:
        rep.folders = out
        if refused:
            rep.stayed["refused"] = refused
    return out


def runner_folder_shaped(f: str) -> bool:
    """R136 (item 4): a runner's folder as this tool names it (runner_folder): absolute, no ".." part, directly under
    the runners' own folder, owner-name of a repository's letters. A name read from the state or the journal is
    taken only in this shape; whether it is a link is read where it is used (clear_folder)."""
    rest = f[len(RUNNERS_HOME):] if f.startswith(RUNNERS_HOME) else ""
    return bool(rest) and ".." not in f.split("/") and re.fullmatch(r"[A-Za-z0-9_.-]+-[A-Za-z0-9_.-]+", rest) is not None \
        and rest not in (".", "..")


def names_unread(host: Host) -> list[str]:
    """R136 (item 4): the state or a journal that is there and could not be read: the third answer, so nothing is
    deleted on its word. A file that is not there is no answer of this kind (nothing was written yet)."""
    bad = []
    path = state_path(host)
    _, why = read_record_file(path)  # R205: the one reader of the record, its three answers
    if why:
        bad.append(f"{path} ({why})")
    for j in (os.path.join(host.state_dir(), "journal.log"), os.path.join(host.record_dir(), "journal.log"),
              left_behind_path(host)):  # R136 (fault 2): what stayed, as an earlier uninstall wrote it
        _, why = host.read_checked(j)
        if why:
            bad.append(f"{j} ({why})")
    return bad


def leave_folders(host: Host, rep: Report | None = None) -> list[tuple[str, str, dict]]:
    """R136 (the owner's word, 2026-11-25): every folder the uninstall deletes or empties, with whose rule decides what
    in it is ours. "tool": only this tool writes there (as root, or as you): ours is what it wrote, by exact name
    (a name to "file" or "dir"); anything else stays with the folders above it. "runner": a job can write there (as
    the runner user): ours is what the runner user owns; anything else stays. The test walks this list."""
    known = {os.path.basename(f.rstrip("/")) for f in known_folders(host, rep)}
    # R136 (fault 2; the owner's change 3, LIMIT): a runner's folders an earlier uninstall left (left-behind.txt in the
    # person's record) are still ours by name in this tool's two root-owned folders: in HOOKS_ROOT/<name>, the two
    # fixed hook files, and that folder; in RECORDS_ROOT, a folder of that name. Each folder only by rmdir (EMPTY); no
    # other file by that name (seen/<name> is not), and nothing in a folder a job could write
    told = {os.path.basename(f) for f, k in ((f, stayed_shape(f)) for f in stayed_on_record(host, whole=True)[0])
            if f != f"/home/{RUNNER_USER}" and k == "runner" or os.path.dirname(f) == HOOKS_ROOT} - known
    bases = sorted(known.union(told))
    hooks = HOOK_FILES
    out = [(f, "runner", {}) for f in known_folders(host, rep)]
    out += [(records_dir_of(f), "runner", {}) for f in known_folders(host, rep)]
    out += [(f"{HOOKS_ROOT}/{b}", "tool", hooks) for b in bases]
    out += [(SEEN_ROOT, "tool", {b: "file" for b in sorted(known)})]
    out += [(RECORDS_ROOT, "tool", {"seen": "dir", **{b: "dir" for b in bases}})]
    out += [(f"/home/{RUNNER_USER}", "runner", {})]
    out += [(HOOKS_ROOT, "tool", {"minions.py": "file", "hold.py": "file", **{b: "dir" for b in bases}})]
    units = {(r or {}).get("unit") for r in (load_state(host).get("runners") or {}).values()}
    out += [(unit_path(u) + ".d", "tool", {DROPIN: "file"}) for u in sorted(x for x in units if x)]
    return out


def clear_folder(host: Host, path: str, kind: str, names: dict, rep: Report) -> tuple[str, list[str]]:
    """R136: one folder of leave_folders. Answers ("gone", []), ("stays", what stayed: tops only, each with why) or
    ("unread", why): the last when ours could not be deleted, or what is in it could not be read (the stop line's case).
    Nothing is followed and nothing on another file system is entered; only ours is deleted."""
    if root_test(host, path) is False:
        return "gone", []
    if kind == "runner":
        # R136 (item 4): a link where a folder of ours should be is not followed and nothing where it points is
        # deleted; the link itself is the folder above's to take (as what the runner user made, or named as what stayed)
        rc, here = as_runner(host, ["find", path, "-maxdepth", "0", "-printf", "%D %y\n"])
        if rc == 0 and str(here).strip(BLANKS).endswith(" l"):
            rep.ok(f"{path} is a link, not a folder: not followed, and nothing where it points is deleted; the link "
                   "itself goes with the folder that holds it, or is named there")
            return "link", []
        # R309: read right before each delete, since uninstall can wait long for a job: find -xdev goes into a mounted
        # folder of the same disk. The home's own place may be a mount: what is in it is the runner user's home
        m, why = mounts_inside(host, path, itself=path != f"/home/{RUNNER_USER}")
        if why:
            return "unread", [f"whether a disk or a folder is mounted in {path} could not be read ({why}), so nothing in it was "
                              "deleted"]
        if m:
            return "unread", [f"a disk or a folder is mounted in {path} ({mounted_names(m)}), so nothing in it was deleted; "
                              f"taking it away deletes nothing: {umount_step(m)}"]
        # R136 (the owner's fault 1): a job can leave folders of its own with no write right for it (Go's module cache
        # does); nothing in one is unlinked. The runner user gives itself back the rights on the folders IT owns inside
        # this one, as itself, one file system (-type d never matches a link, so none is followed); root changes no mode
        give_rights_back(host, [path])
        # as the runner user, from / (admin_cwd): what it owns; a link is unlinked, never followed; -xdev: one file system
        as_runner(host, ["find", path, "-xdev", "-mindepth", "1", "-user", RUNNER_USER, "-delete"])
        rc, here = as_runner(host, ["find", path, "-maxdepth", "0", "-printf", "%D %y\n"])
        # read back for ANYTHING left: what the runner user did not make is named and not entered (F), what it still
        # owns is named too (O); each record ends with a NUL (item 4: a name may hold a line feed)
        rc2, out = as_runner(host, ["find", path, "-xdev", "-mindepth", "1", "!", "-user", RUNNER_USER, "-prune",
                                    "-printf", "F\t%D\t%u\t%y\t%P\\0", "-o", "-printf", "O\t%D\t%u\t%y\t%P\\0"])
        dev = str(here).strip(BLANKS).split(" ")[0]
        records = [r.split("\t", 4) for r in nul_items(out)]
        if rc != 0 or rc2 != 0 or not dev or any(len(w) != 5 for w in records):
            # an entry whose owner could not be read is not taken for foreign or gone
            return "unread", [f"what is in {path} could not be read as {RUNNER_USER} ("
                              + (code_words("find", rc2, out, tail(out)) if rc == 0 else
                                 code_words("find", rc, here, tail(here))) + ")"]
        left, own = [], []
        for k, d_, who, y, name in records:
            mounted = d_ != dev and y == "d"
            if k == "F" or mounted:
                what = {"d": "a folder", "l": "a link", "f": "a file"}.get(y, "a thing")
                left.append((name, f"{name} ({what} of {who}" + (", a disk mounted there" if mounted else "") + ")"))
            else:
                own.append(name)
        # a folder of the runner user's that holds what stays is held by it; anything else of its own is the third
        # answer: it could not be deleted, and the user is not deleted while it sits here
        mine = [n for n in own if not any(f.startswith(n + "/") for f, _ in left)]
        if mine:
            more = f" and {len(mine) - LEFT_ON_SCREEN} more" if len(mine) > LEFT_ON_SCREEN else ""
            return "unread", [f"what the runner user made in {path} could not be deleted as that user: "
                              f"{', '.join(mine[:LEFT_ON_SCREEN])}{more} (read back after its delete)"]
        if left:
            return "stays", [w for _, w in left]
        if path == f"/home/{RUNNER_USER}":
            return "gone", []  # emptied: the home itself goes after its user (remove_runner_user)
        if path.startswith(RUNNERS_HOME):
            as_runner(host, ["rmdir", path])
        else:
            sudo(host, ["rmdir", path])
    else:
        entries = host.listdir_or_none(path)
        if entries is None:
            return "unread", [f"{path} could not be listed"]
        for n in entries:
            if names.get(n) == "file":
                sudo(host, ["rm", "-f", f"{path}/{n}"])  # refuses a folder of that name: then it stays, named
            elif names.get(n) == "dir":
                sudo(host, ["rmdir", f"{path}/{n}"])  # an emptied folder of ours; refuses a file of that name
        entries = host.listdir_or_none(path)
        if entries is None:
            return "unread", [f"{path} could not be listed after its delete"]
        ours = [n for n in entries if names.get(n) == "file" and root_test(host, f"{path}/{n}") is not False
                and not host.isdir(f"{path}/{n}")]
        if ours:
            return "unread", [f"{path}/{n} could not be deleted (read back after its delete)" for n in ours]
        if entries:
            return "stays", [n + (" (a folder)" if host.isdir(f"{path}/{n}") else "") for n in entries]
        sudo(host, ["rmdir", path])
    after = root_test(host, path)
    if after is None:
        return "unread", [f"whether {path} is deleted could not be read (read back after its delete"
                          f"{'; ' + test_why(path) if test_why(path) else ''})"]
    if after:
        return "unread", [f"{path} could not be deleted (read back after its delete)"]
    return "gone", []


def give_rights_back(host: Host, starts: list[str]) -> None:
    """R136 (the owner's fault 1, LIMIT, widened 2026-11-25: the folder being cleared is included): as the runner user
    only, only on folders it owns, each start and what is inside it, one file system, no link followed (find -P: a
    start that is a link is the link itself, and -type d never matches a link); `;` so a folder is opened only after
    its right is back. A start of root's (/tmp, /var/tmp, /dev/shm) is not the runner user's, so it is not changed."""
    as_runner(host, ["find", *starts, "-xdev", "-type", "d", "-user", RUNNER_USER, "!", "-perm", "-u+rwx", "-exec",
                     "chmod", "u+rwx", "{}", ";"])


HANDED_ONLY = {"handed", "public_handed", "public_unlisted", "public_listed", "home_not_handed", "public_gone"}
# R136: what root was handed is not, alone, what stayed for not being ours (the runner user's own kept records,
# handed so no number without a user owns them)
LEFT_BEHIND = "left-behind.txt"  # R136: in the person's record, the whole list of what stayed at each uninstall
LIST_IS = (f"{LEFT_BEHIND}, this tool's list of what stayed on this computer at an uninstall, which a later run reads "
           "and this tool never deletes: it is yours to delete")  # R310 (seen 2026-12-13): never "not written by this tool"


def left_behind_path(host: Host) -> str:
    return os.path.join(host.record_dir(), LEFT_BEHIND)


def record_left_behind(host: Host, foreign: dict, carried: dict | None = None, mark: str = "") -> str | None:
    """R136: the whole list of what stayed, into the person's record (the screen shows up to LEFT_ON_SCREEN of each):
    a header line with the time, then one line per thing, "<folder>: <what>". Each line is cleaned as a printed line
    and a journal line are (rule 31 B; the owner's item 4): a name a job chose may hold a line feed, a tab, anything.
    R222: every leave that reaches its census writes its own section, also when nothing stayed, and the list is read
    by its latest section, so an entry ends. `carried` ({folder: (time, [what])}) is what this run said again from
    an earlier section and itself tested as still there: written after "# as the uninstall of TIME found it", so
    the time it was found travels with it; `mark` (HOME_MADE_MARK) ends the section when given. The file is only
    added to: never cut, rewritten or deleted."""
    text = "".join(f"{p_}: {plain(w)[0]}\n" for p_ in sorted(foreign) for w in foreign[p_][1])
    by_time: dict = {}
    for p_, (stamp, what) in sorted((carried or {}).items()):
        by_time.setdefault(stamp, []).extend(f"{p_}: {plain(w)[0]}\n" for w in what)
    text += "".join(f"# as the uninstall of {stamp} found it\n" + "".join(rows) for stamp, rows in sorted(by_time.items()))
    text += f"{mark}\n" if mark else ""
    try:
        host.keep_in_record(LEFT_BEHIND, f"# {host.now().strftime('%Y-%m-%dT%H:%M:%SZ')} uninstall: what stayed, not "
                                         f"made by this tool or its runner user\n{text}")
        return left_behind_path(host)
    except OSError:
        return None


PUBLIC_KEY = "/tmp, /var/tmp, /dev/shm"  # how left-behind.txt names the public places (PUBLIC_TMP, below)


def stayed_shape(folder: str) -> str:
    """R136 (the owner's fault 2): the kind of a folder named in left-behind.txt, read only when it has the shape of
    one this tool empties: "runner" (a job could write there), "tool", "public", or "" (not one of ours: not used)."""
    home = f"/home/{RUNNER_USER}"
    base = os.path.basename(folder)
    shaped = re.fullmatch(r"[A-Za-z0-9_.-]+-[A-Za-z0-9_.-]+", base) is not None and ".." not in folder.split("/")
    if folder == PUBLIC_KEY:
        return "public"
    if folder == home or runner_folder_shaped(folder) or (os.path.dirname(folder) == RECORDS_ROOT and shaped
                                                           and base != "seen"):
        return "runner"
    if folder in (RECORDS_ROOT, SEEN_ROOT, HOOKS_ROOT) or (os.path.dirname(folder) == HOOKS_ROOT and shaped):
        return "tool"
    if re.fullmatch(r"/etc/systemd/system/actions\.runner\.[A-Za-z0-9_.@-]+\.service\.d", folder):
        return "tool"
    return ""


def stayed_on_record(host: Host, whole: bool = False) -> tuple[dict, str]:
    """R136 (the owner's fault 2, 2026-11-25): what stayed at an earlier uninstall, as left-behind.txt says it (this
    tool's own file in the person's record; uninstall --all deletes the state, the record stays): {folder: (time,
    [what])}, each folder as its latest uninstall named it, and why it could not be read (the third answer). A source
    of names (the owner's change 3): a line not of the shape of a folder this tool empties is not read; by a name read
    here root removes only the two fixed hook files (job-started.sh, job-completed.sh) and an EMPTY folder of that
    name, inside this tool's two root-owned folders (leave_folders); nothing in a folder a job could write. A file there
    that could not be read stops the leave before anything changes (names_unread). No file: {} (today's words stand).
    R222: what is SAID is read from the latest section only (a later section ends every entry before it); `whole`
    reads every section, as before, for the names a leave acts by, so nothing more is deleted than before."""
    text, why = host.read_checked(left_behind_path(host))
    if why:
        return {}, why
    out, stamp = {}, ""
    for line in lines_of(text or ""):
        if line.startswith("# ") and " uninstall: " in line:
            out, stamp = ({} if not whole else out), line[2:].split(" ", 1)[0]  # R222: a later section ends the earlier
            continue
        carried = re.fullmatch(r"# as the uninstall of (\S+) found it", line)
        if carried and stamp:  # R222: what that section's leave said again, with the time it was found
            stamp = carried.group(1)
            continue
        folder, sep, what = line.partition(": ")
        if not sep or not stamp or not stayed_shape(folder):
            continue  # a line this tool did not write in this shape is not read
        if out.get(folder, ("",))[0] != stamp:
            out[folder] = (stamp, [])
        out[folder][1].append(what)
    return out, ""


def stayed_still_said(host: Host, rep: Report | None = None) -> dict:
    """R222: what the latest section of the list says stayed, less an entry at or inside the runner user's home where a
    setup of this tool has made that user since. The state says so: runner_user_made, which the leave that keeps that
    home takes away (remove_runner_user) and only setup's useradd sets again; setup stops while that home is there, so
    the home was new. Read from the state as this run began (rep.user_made_at_start), as uninstall --all deletes the
    state before its census."""
    made = load_state(host).get("runner_user_made") or (rep is not None and rep.user_made_at_start)
    home = f"/home/{RUNNER_USER}"
    return {f: v for f, v in stayed_on_record(host)[0].items()
            if not (made and (f == home or f.startswith(home + "/")))}


HOME_MADE_MARK = "# the runner user's home stayed: this tool made that user and it is no longer here"


def home_made_on_record(host: Host) -> bool:
    """R222: the latest section of the person's list holds HOME_MADE_MARK: the leave that wrote it named the runner
    user's home as kept, with this tool's record then saying this tool made that user and it is no longer here."""
    text, why = host.read_checked(left_behind_path(host))
    mark = False
    for line in lines_of("" if why else text or ""):
        if line.startswith("# ") and " uninstall: " in line:
            mark = False
        elif line == HOME_MADE_MARK:
            mark = True
    return mark


def home_on_record(host: Host) -> bool:
    """R136 (fault 2): the person's record says an uninstall of this tool left the runner user's home, holding what that
    user did not make. Only a run that reached its census writes it, and the home is cleared only before this tool's
    own userdel, so it says this tool made that user and removed it. R222: only where that leave is the latest thing
    this tool did with that user (stayed_still_said: not where a setup of this tool has made it since)."""
    return f"/home/{RUNNER_USER}" in stayed_still_said(host)


def foreign_stayed(rep: Report, path: str, kind: str, left: list[str]) -> None:
    """R136: what stayed in one folder, for the census (named with why, no command) and for the person's record."""
    rep.stayed.setdefault("foreign", {})[path] = (kind, left)


def exists_as_root(host: Host, path: str) -> bool:
    """A path that could not be read counts as there, so a removal never reads "gone" from a refused read (R71)."""
    return root_test(host, path) is not False


def unit_path(unit: str) -> str:
    return f"/etc/systemd/system/{unit}"


RUNNING_STATES = ("active", "activating", "deactivating", "reloading", "refreshing")


def unit_read(host: Host, unit: str) -> tuple[str, str]:
    """R167 (family rule 30, rule 6's three answers): one read of a unit, as systemd answers it now: ("gone", state)
    when systemd no longer has it loaded and nothing of it is active (G6.5's lesson); ("stopped", state) when it is
    loaded but not running (inactive, or failed: R132); ("running", state); or ("unread", why) when systemctl did not
    answer (no manager reached, a timeout, an answer without both fields) or answered a word neither running nor
    stopped: never taken as gone or stopped. A slice is
    never "not-found": systemd makes any slice from its name alone (seen on a stock Ubuntu 24.04, systemd 255: a slice
    never made reads LoadState=loaded). So a slice is gone when it is inactive with no file and no drop-in loaded."""
    rc, out = host.run(systemctl("show", unit, "-p", "LoadState", "-p", "ActiveState", "-p", "FragmentPath",
                                 "-p", "DropInPaths"))
    got = dict(x.split("=", 1) for x in lines_of(out) if "=" in x)
    if rc != 0 or not got.get("ActiveState") or not got.get("LoadState"):
        first = last_line(out)
        return "unread", code_words("systemctl", rc, out, first[:160])
    act = got["ActiveState"]
    if act in RUNNING_STATES:
        return "running", act
    if act == "inactive" and (got["LoadState"] == "not-found" or (
            unit.endswith(".slice") and not got.get("FragmentPath") and not got.get("DropInPaths"))):
        return "gone", act
    if act in ("inactive", "failed"):
        return "stopped", act
    # R167 (2026-11-24): stopped is said only from the two words seen; any other word (one a
    # later systemd adds, too) is named and could not be read
    return "unread", f"systemctl answered ActiveState={act[:60]}, a word this tool does not read as stopped"


def unit_words(unit: str, read: tuple[str, str]) -> str:
    """What was read of one unit, as the stop lines say it."""
    kind, what = read
    return f"{unit}: could not be read ({what})" if kind == "unread" else f"{unit}: {kind} ({what})"


def gone_or_stop(host: Host, unit: str, rep: Report, again: str) -> bool:
    """After a unit's removal: read gone, or a stop that says what was read (a read with no answer is said so)."""
    read = unit_read(host, unit)
    if read[0] == "gone":
        return True
    if read[0] == "unread":
        rep.stop(f"whether {unit} is gone could not be read ({read[1]}). " + settle_first(f"{C0}{again}{C1}"))
    else:
        rep.stop(f"{unit} is still there after its removal ({read[0]}, {read[1]}). " + unit_next(unit, read, f"{C0}{again}{C1}"))
    return False


def remove_github_side(gh: GitHub, host: Host, repo: str, mine: dict, rep: Report, data: dict | None = None) -> bool:
    """G6.1, G6.6: the GitHub side goes first. The runner's own removal runs as the runner user, the removal token on
    standard input (INV2); never by entering the runner's home as the person. If it cannot run: GitHub's API deletes
    the runner. Either way, read back that GitHub no longer lists it."""
    s, r = read_runner(gh, repo, mine["name"])
    if s != 200:
        rep.stop(f"GitHub could not be read for {repo}'s runners ({code_said(s, gh)}): nothing on this computer is deleted yet. "
                 + github_next(s, repo, gh=gh) + moved_lines_words(data or {}, repo))  # R313
        return False
    if r is None:
        rep.ok(f"GitHub no longer lists {mine['name']} for {repo}")
        return True
    folder = mine.get("folder") or ""
    own = False
    if folder and not runner_gone(host) and exists_as_root(host, f"{folder}/.runner"):  # R167: none as a gone user
        s, d = gh.api("POST", f"repos/{repo}/actions/runners/remove-token")
        token = (d or {}).get("token") if s in (200, 201) else None
        if token:
            journal(host, "config.sh remove", f"{repo} {mine['name']} (as {RUNNER_USER}, token by standard input)")
            rc, out = as_runner(host, [*RUNNER_ENV, "bash", "-c", REMOVE_SCRIPT, "minions-remove", folder],
                                input=token + "\n")  # R143
            out = mask(out, token)
            token = None  # dropped (INV2)
            own = rc == 0
            if not own:
                rep.warn(f"the runner's own removal did not finish ({tail(out)}); GitHub's API removes it instead")
    if not own:
        journal(host, "DELETE runner", f"{repo} {mine['name']} id {r.get('id')}")
        s, _ = gh.api("DELETE", f"repos/{repo}/actions/runners/{r['id']}")
        if s not in (204, 404):
            did = "GitHub did not remove" if s else "GitHub gave no clear answer to removing"  # R377
            rep.stop(f"{did} {mine['name']} ({code_said(s, gh)}): nothing on this computer is deleted yet. "
                     + github_next(s, repo, gh=gh))
            return False
    s, back = read_runner(gh, repo, mine["name"])
    if s != 200 or back is not None:
        rep.stop((f"GitHub still lists {mine['name']} for {repo}: nothing on this computer is deleted yet. "
                  + came_back("GitHub's list", "a removal can take GitHub a moment to show",  # R377: GitHub did answer
                              f"remove {mine['name']} on GitHub yourself (the repository's Settings, Actions, Runners)")) if s == 200 else
                 f"GitHub could not be read back for {repo}'s runners ({code_said(s, gh)}): nothing on this computer is deleted "
                 "yet. " + github_next(s, repo, gh=gh) + moved_lines_words(data or {}, repo))  # R313
        return False
    rep.ok(f"GitHub no longer lists {mine['name']} for {repo} (" +
           ("the runner's own removal, as the runner user" if own else "removed through GitHub's API") + "), read back")
    return True


def remove_service(host: Host, mine: dict, rep: Report, again: str = "uninstall") -> bool:
    """R127 (rule 28): the runner's unit and our drop-in, taken out by this tool as root's own files (never through
    the runner's svc.sh); the runner's own note of its unit removed as the runner user; read back gone. Safe to run
    again. The runner's `config.sh remove` refuses while that note is there, so this comes before it."""
    unit, folder = mine.get("unit") or "", mine.get("folder") or ""
    if not unit and folder:
        if runner_gone(host):
            unit = unit_named_by_runner(host, folder, mine.get("name"))
        else:
            rc, named = as_runner(host, ["cat", f"{folder}/.service"])
            unit = named.strip(BLANKS) if rc == 0 else ""
    if unit and not re.fullmatch(UNIT_RE, unit):
        rep.stop(f"the runner's unit name {unit!r} is not one this tool writes: nothing is removed. Check the "
                 "runner's .service file (a job can change it), then run the same command again")
        return False
    if folder and not runner_gone(host) and exists_as_root(host, f"{folder}/.service"):  # R167: stays with the home
        journal(host, "remove", f"{folder}/.service")
        as_runner(host, ["rm", "-f", f"{folder}/.service"])
    if unit:
        if exists_as_root(host, unit_path(unit)):
            journal(host, "remove unit", unit)
            sudo(host, systemctl("disable", unit))
            sudo(host, ["rm", "-f", unit_path(unit)])
        if exists_as_root(host, unit_path(unit) + ".d"):
            journal(host, "remove drop-in", f"{unit_path(unit)}.d")
            answer, what = clear_folder(host, unit_path(unit) + ".d", "tool", {DROPIN: "file"}, rep)  # R136: ours only
            if answer == "stays":
                foreign_stayed(rep, unit_path(unit) + ".d", "tool", what)
            elif answer == "unread":
                rep.stop(f"could not delete our drop-in: {'; '.join(what)}. " + (settle_first() if RAN_OUT else  # R267: one that was late may answer
                         "Nothing would delete it differently on a second run. Your next step: settle what is in it first; "
                         "then run the same command again"))
                return False
        sudo(host, systemctl("daemon-reload"))
        sudo(host, systemctl("reset-failed", unit))  # R132: a failed unit stays loaded until its failure is forgotten
        if not gone_or_stop(host, unit, rep, again):
            return False
    stayed = [p_ for p_ in (rep.stayed.get("foreign") or {}) if unit and p_ == unit_path(unit) + ".d"]
    rep.ok("the runner's service and our drop-in are gone, read back" + (
        f"; the drop-in's folder {stayed[0]} stays: it holds what this tool did not write, named at the end"
        if stayed else ""))
    return True


def remove_folders(host: Host, repo: str, mine: dict, rep: Report, for_setup: bool = False) -> bool:
    """The runner's own folders (only under the runner user's runners folder), its hooks and its jobs' records."""
    folder = mine.get("folder") or ""
    records = records_dir_of(folder) if folder else ""
    kept = keep_jobs_record(host, records, rep) if records and exists_as_root(host, records) else "nothing"
    if kept is False:
        records = ""  # G6.10: not kept in the person's record, so not deleted (rule 6)
    ours = folder if folder.startswith(RUNNERS_HOME) and "/.." not in folder else ""
    gone = runner_gone(host)
    if gone and ours:
        # R167 (FAULT 2): the runner's folder is inside the home of a user that is gone: nothing is tried as that
        # user, and root deletes nothing in that home (rule 28); it stays with the home, named at the end with why
        ours = ""
        if root_test(host, f"/home/{RUNNER_USER}") is not False:
            rep.stayed["home"] = kept_home_why(host)  # change 2: what stayed carries its own why
            rep.stayed["home_made"] = kept_home_said_made(host)
    paths = [x for x in (ours, hook_dir(repo), records) if x]
    rules = {p_: (k, n) for p_, k, n in leave_folders(host, rep)}
    left, linked = [], []
    for path in paths:
        if path == ours and exists_as_root(host, path):
            stays = keep_env(host, repo, folder, mine, rep)  # R209: before anything in the folder is deleted
            if stays and for_setup:  # R209: each kind its own step, the one that ends this stop
                rep.stop(f"{'; '.join(w for w, _ in stays)}. It is a settings file of the runner's, so this setup "
                         f"deletes nothing in {folder}. "
                         + " ".join(("Your next step " if i == 0 else "And for the next one, your step ") + st + "."
                                    for i, (_, st) in enumerate(stays)) + " Then run the same setup again")
                return False
            if stays:
                foreign_stayed(rep, path, "runner", [f"{w} (so the folder stays with it)" for w, _ in stays])
                continue
        if exists_as_root(host, path):
            journal(host, "delete", path)
            # R128 (rule 28): what the runner user can write is deleted as the runner user, who can take only what it
            # could already; root then removes an emptied records folder with rmdir, which follows nothing. R136: in
            # each, only ours is deleted (leave_folders says by which rule); what is not ours stays, named.
            kind, names = rules.get(path) or (("runner", {}) if path in (folder, records) else
                                              ("tool", HOOK_FILES))
            answer, what = clear_folder(host, path, kind, names, rep)
            if answer == "stays":
                foreign_stayed(rep, path, kind, what)
            elif answer == "unread":
                left.append(f"{path} ({'; '.join(w.replace(' (read back after its delete)', '') for w in what)})")
            elif answer == "link":
                linked.append(path)
    if left:
        rep.stop(f"could not delete {', '.join(left)} (each read back after its delete)" + (
                     f". {settle_first()}" if RAN_OUT else  # R267
                     ": nothing would delete it differently on a second run. Your next step: settle what is in it first (a "
                     "file a job left that its user cannot delete, or a disk mounted inside); then run the same command "
                     "again"))
        return False
    stays = (f"; the runner's folder {folder} stays inside /home/{RUNNER_USER}, named at the end with why"
             if gone and rep.stayed.get("home") and folder else "")
    foreign = [p_ for p_ in paths if p_ in (rep.stayed.get("foreign") or {})]
    # R136 (the owner's item 6): the line says what was read; a folder read as a link is not said deleted
    rep.ok((f"{', '.join(linked)} {'was' if len(linked) == 1 else 'were'} read as a link, not a folder: not followed, and "
            "nothing where it points is deleted; its hooks are deleted, read back" if linked else
            "its hooks are deleted, read back" + stays if stays else
            "the runner's folders and its hooks are deleted, read back")
           + (f"; its jobs' records are in your record ({host.record_dir()})" if kept == "kept" else "")
           + (f"; what is ours in {', '.join(foreign)} is deleted, and each stays: it holds what "
              f"{held_words(rep, foreign, 'this tool or the runner user did not make')}, named at the end" if foreign else ""))
    return True


def adopt_unfinished(host: Host, data: dict, repos: set[str] | None) -> list[str]:
    """R71: a setup cut part-way left a half-made runner (a folder, maybe a registration or a service). Its record
    joins the runners to remove, so `uninstall` and `setup` again find it instead of saying there is nothing."""
    half = data.get("setting_up") or {}
    took = sorted(r for r in half if repos is None or r in repos)
    if not took:
        return []
    runners = data.setdefault("runners", {})
    for r in took:
        entry = half.pop(r)
        runners.setdefault(r, {**entry, "unit": entry.get("unit") or "", "unfinished": entry.get("time")})
    if not half:
        data.pop("setting_up", None)
    save_state(host, data)
    return took


def remove_one(gh: GitHub, host: Host, repo: str, data: dict, rep: Report, wait_s: int, poll_s: float,
               next_cmd: str) -> bool:
    """G6.1: drain, the GitHub side first (G6.6), then the service, then the folders. Each step is journaled before it
    runs and is safe to run again (G6.4): a removal cut part-way is finished by running uninstall again."""
    mine = data["runners"][repo]
    if not mine.get("removing"):
        journal(host, "uninstall", f"{repo} {mine.get('name')}")
        mine["removing"] = host.now().strftime("%Y-%m-%dT%H:%M:%SZ")
        save_state(host, data)
    folder = mine.get("folder") or runner_folder(repo)  # R167 (answer 5): load_state gives it back to a hand edit
    s, listed = read_runner(gh, repo, mine["name"])
    if s != 200:
        rep.stop(f"GitHub could not be read for {repo}'s runners ({code_said(s, gh)}): nothing is changed. "
                 + github_next(s, repo, gh=gh) + moved_lines_words(data, repo))  # R313
        return False
    if listed is not None:
        if hold_runner(gh, host, repo, data, rep, "removal") is None:
            return False
        state = wait_idle(gh, host, repo, mine, wait_s, poll_s, rep, next_cmd, moved_lines_words(data, repo))
        if state == "running":
            return False
        rep.ok(f"drained: no job runs on {mine['name']}")
    elif folder:
        try:
            worker = runner_pids(host, folder, "Runner.Worker")
        except PidsUnread as e:  # R167: never "no job runs" from a read that could not answer
            rep.wait(f"whether a job process of this runner runs here could not be read ({e}), while GitHub no "
                     "longer lists it; nothing is cut. " + settle_first(f"{C0}{next_cmd}{C1} again"))
            return False
        if worker:
            rep.wait(f"a job process of this runner still runs here, while GitHub no longer lists it; nothing is cut. "
                     + came_back("this runner's job processes", "a job ends by itself, at the latest at its own "
                                 "timeout, 360 minutes unless the workflow sets another", "end that process by its "
                                 f"PID; then {C0}{next_cmd}{C1} again"))
            return False
    unit = mine.get("unit") or ""
    if not unit and folder:  # R96: a setup cut before it recorded the unit; the runner's own file names it
        unit = unit_named_by_runner(host, folder, mine.get("name"))
    again = f"{tool_cmd()} {next_cmd}"
    if pids_or_unread(host, folder) or (unit and unit_read(host, unit)[0] != "gone"):
        if not stop_runner(host, unit, folder, rep, drained=True, repo=repo):
            return False
    if unit:  # R167 (rule 30): read stopped before anything of it is removed; not read stopped, nothing is
        read = unit_read(host, unit)
        if read[0] not in ("stopped", "gone"):
            rep.stop(f"the runner's service was told to stop and reads {unit_words(unit, read)}: nothing of it was "
                     "removed. " + unit_next(unit, read, f"{C0}{again}{C1}"))
            return False
    # The runner's own `config.sh remove` refuses while its service is installed, so the unit goes first, taken out
    # by this tool (R127); the GitHub side still goes before anything of its folders is deleted (G6.6).
    if not remove_service(host, {**mine, "unit": unit}, rep, again):  # the record itself is not changed here
        return False
    if not remove_github_side(gh, host, repo, mine, rep, data):
        return False
    if not remove_folders(host, repo, mine, rep, for_setup=next_cmd.startswith("setup ")):
        return False
    journal(host, "removed", f"{repo} {mine.get('name')}")
    end_restart_hold(host, repo, data, "its runner was removed")  # R154: never said held for a runner gone or set up anew
    data["runners"].pop(repo, None)
    save_state(host, data)
    ask_off_with_the_last(host, rep)
    rep.ok(f"uninstalled: {repo} has no runner on this computer now")
    return True


# ------------------------------------------------------------------------------------------------------- G8.4 doctor
@record_guard
def doctor(repo: str | None = None, host: Host | None = None, gh: GitHub | None = None, out=None,
           interactive: bool | None = None) -> int:
    """G8.4, INV8: every promise of G2 and G4 read back on this computer as it is now, and a half-done step finished
    or undone. It changes nothing else: a promise not kept is named with its way on, and the last line says how many.
    A read it cannot make (no admin rights open here) is said as not read, never as kept."""
    host = host or Host()
    gh = gh or GitHub(host)
    rep = Report(out)
    if repo and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        rep.stop(f"not a repository name: {repo!r} (write owner/name)")
        return rep.code()
    if host.system() == "Windows":
        return doctor_on_windows(repo, host, gh, rep)
    if home_unread(host):  # R399
        rep.warn(home_unread(host))
    data = load_state(host)
    wanted = None if repo is None else {repo}
    half = sorted(r for r in (data.get("setting_up") or {}) if wanted is None or r in wanted)
    cut = sorted(r for r, m in (data.get("runners") or {}).items()
                 if (wanted is None or r in wanted) and (m.get("removing") or m.get("unfinished")))
    repos = sorted(r for r in (data.get("runners") or {}) if wanted is None or r in wanted)
    if not (half or repos):
        if lost_stop(host, rep, data):  # R210: "nothing to check" is never said over what carries this tool's names
            return rep.code()
        rep.ok(f"no runner of ours serves {repo} on this computer: nothing to check" if repo else
               "no runner of ours on this computer: nothing to check")
        return rep.code()
    interactive = host.isatty() if interactive is None else interactive
    open_ = (0, "") if interactive or half or cut else host.run(["sudo", "-n", "true"])
    if late(open_[1]):  # R266: a sudo that gave no answer is not admin rights closed: nothing is read on it
        rep.stop(late_words("sudo, asked whether admin rights are open (sudo -n true),", open_[1], "so whether they are "
                            "was not read, and no promise was read on it") + ". " + settle_first("run doctor again"))
        return rep.code()
    if open_[0] == 0:
        # INV8: finishing a half-done step is an admin step; with no terminal to ask, the need line says how.
        admin = ask_admin_once(host, rep, interactive, "doctor" if repo is None else f"{C0}doctor {repo}{C1}")
        if not admin:
            return rep.code()
    else:
        admin = False
        _ASKED["admin"] = "no terminal"  # R265: a refused step's next step names no password typed
        rep.warn("admin rights are not open here and no terminal can ask: what only an admin can read is said as "
                 "not read below; run doctor in your own terminal to read it all")
    broken: list[str] = []
    # INV8: a setup or a removal cut part-way is finished (a removal) or undone (a setup), read back.
    for rp in sorted(set(half) | set(cut)):
        adopt_unfinished(host, data, {rp})
        rep.ok(f"a {'setup' if rp in half or data['runners'][rp].get('unfinished') else 'removal'} of {rp} here was "
               "cut part-way: what it made is taken away, read back")
        if not remove_one(gh, host, rp, data, rep, DRAIN_WAIT_S, 10, f"doctor {rp}"):
            return rep.code()
        rep.ok(f"{C0}setup {rp}{C1} sets it up again, fresh, when you want it")
    not_read: list[str] = []
    for rp in [r for r in repos if r not in cut]:
        broken += doctor_one(gh, host, rp, data["runners"][rp], rep, not_read)
    rc, active = host.run(systemctl("is-active", f"{WATCH_UNIT}.timer"))
    if late(active):  # R266: never "setup again puts it back" from a systemctl that gave no answer
        rep.warn(late_words("systemctl, asked whether the watch's timer is active,", active, "so that was not read"))
        not_read.append("the watch's timer")
    elif active.strip(BLANKS) == "active":
        rep.ok("the watch's timer is active")
    else:
        rep.warn(f"the watch's timer is {answer_or_words(active)}: setup again puts it back")
        broken.append("the watch")
    kind, words = copy_version_line(host, repos[0] if len(repos) == 1 else None)  # G4.10 (R101); R193
    (rep.ok if kind == "ok" else rep.warn)(words)
    if kind != "ok" and "could not be read" not in words:
        broken.append("the watch's copy of the tool")
    if broken:
        rep.stop(f"{len(broken)} promise(s) not kept here: {', '.join(broken)}. Nothing was changed: run the command "
                 "each line above names, then doctor again")
    else:
        rep.ok("every promise of the install read back as kept" + ("" if admin and not not_read else
                                                                   ", of those that could be read")
               + (f" (not read: {', '.join(not_read)})" if not_read else ""))
    return rep.code()


def service_now(host: Host, unit: str) -> tuple[int, str, list[str]]:
    """The boot service as systemd holds it against what setup wrote: systemctl's code and answer, and what differs."""
    rc, out = host.run(systemctl("show", unit, "-p", "Slice", "-p", "Nice", "-p", "CPUWeight", "-p", "Restart",
                                  "-p", "Wants", "-p", "UnitFileState", "-p", "User", "-p", "OOMPolicy"))
    got = dict(x.split("=", 1) for x in lines_of(out) if "=" in x)
    want = {"Slice": SLICE, "Nice": "10", "CPUWeight": "50", "Restart": "on-failure", "UnitFileState": "enabled",
            "User": RUNNER_USER, "OOMPolicy": "continue"}
    off = [f"{k}={as_read(got.get(k))}" for k, v in want.items() if got.get(k) != v]
    if "network-online.target" not in got.get("Wants", ""):
        off.append("Wants has no network-online.target")
    return rc, out, off


def limits_now(host: Host, lim: dict) -> tuple[int, str, list[str], dict]:
    """The limits as systemd holds them against those set up (`lim`): the code, the answer, what differs, what was
    meant."""
    rc, out = host.run(systemctl("show", SLICE, "-p", "CPUQuotaPerSecUSec", "-p", "MemoryMax", "-p", "MemoryHigh",
                                 "-p", "MemorySwapMax"))
    got = dict(x.split("=", 1) for x in lines_of(out) if "=" in x)
    want = {"CPUQuotaPerSecUSec": f"{lim.get('cores')}s", "MemoryHigh": str(lim.get("MemoryHigh")),
            "MemoryMax": str(lim.get("MemoryMax"))}
    if "MemorySwapMax" in lim:  # set up before 0.1.0's no-swap default: not recorded, so not compared
        want["MemorySwapMax"] = str(lim["MemorySwapMax"])
    return rc, out, [f"{k}={as_read(got.get(k))}" for k, v in want.items() if got.get(k) != v], want


def held_now(host: Host, data: dict) -> tuple[list[str], list[str]]:
    """R294 (G5.32): what systemd holds of each runner's boot service and of the limits, read with no admin rights:
    (what is not as setup wrote it, what could not be read and why). An answer that is not systemctl's own form is
    the second, never a difference."""
    differ, unread = [], []
    for repo, mine in sorted((data.get("runners") or {}).items()):
        lim = (mine or {}).get("limits") or {}
        reads = [(f"the boot service for {repo}", service_now(host, mine["unit"]))] if (mine or {}).get("unit") else []
        reads += [(f"the limits for the jobs of {repo}", limits_now(host, lim)[:3])] if lim else []
        for what, (rc, out, off) in reads:
            if late(out) or rc != 0 or not any("=" in x for x in lines_of(out)):
                unread.append(f"{what} ({first_words(rc, out)})")
                continue
            absent = [x for x in off if x.endswith(f"={as_read(None)}")]  # a value the answer does not hold
            if absent:
                unread.append(f"{what} (systemd's answer holds no {', '.join(x.split('=', 1)[0] for x in absent)})")
            if len(absent) < len(off):
                differ.append(f"{what} ({', '.join(x for x in off if x not in absent)})")
    return differ, unread


DOCTORS_OWN = ("the runner's user and its home, the runner's folder, its credential files and the job hooks")


def held_lines(host: Host, data: dict) -> list[tuple[str, str]]:
    """R294, for status: the same reads, made now, and what status leaves to doctor."""
    if not data.get("runners"):
        return []
    differ, unread = held_now(host, data)
    out = []
    if differ:
        out.append(("warn", f"not as setup wrote it, as systemd holds it now: {'; '.join(differ)}. {C0}doctor{C1} names "
                            "the step for each"))
    if unread:
        out.append(("warn", f"could not read {'; '.join(unread)}, so this is not said to be as setup wrote it"))
    if not differ and not unread:
        out.append(("ok", "the boot service and the limits for jobs are as setup wrote them, as systemd holds them now"))
    out.append(("warn", f"not read here, as it needs admin rights: {DOCTORS_OWN}. {C0}doctor{C1} reads them back"))  # never ok: not read
    return out


def watch_set_up(host: Host, data: dict, before: dict | None, now: dt.datetime) -> dict:
    """R294: what a pass of the watch found of its own unit, each runner's and the limits; {} when all read as setup
    wrote them. `since` is kept while the same is so."""
    differ, unread = held_now(host, data)
    for unit, meant in units_written(host, data):
        kind, why = unit_as_meant(host, unit, meant)[:2] if meant else ("unread", "the name in its User= is not known")
        if kind == "differ":
            differ.append(f"{unit} ({why})")
        elif kind == "unread":
            unread.append(f"{unit} ({why})")
    return set_up_found(differ, unread, before, now)


def set_up_found(differ: list[str], unread: list[str], before: dict | None, now: dt.datetime) -> dict:
    found = {"differ": differ, "unread": unread}
    if not differ and not unread:
        return {}
    same = before and {k: before.get(k) for k in found} == found
    return {**found, "since": before["since"] if same else stamp(now)}


def doctor_one(gh: GitHub, host: Host, repo: str, mine: dict, rep: Report, not_read: list[str] | None = None) -> list[str]:
    """One runner's promises, each read now. Returns the names of those not kept; adds to `not_read` the names of
    those that could not be read (R171), which the last line never counts as kept."""
    broken: list[str] = []
    folder, unit, name = mine.get("folder") or "", mine.get("unit") or "", mine.get("name") or ""
    again = f"{C0}setup {repo}{C1} again after {C0}uninstall {repo}{C1}"

    def bad(what: str, words: str) -> None:
        rep.warn(f"{repo}: {words}")
        broken.append(f"{repo} {what}")

    def tardy(what: str, asked: str, out) -> bool:
        """R266: a read whose program gave no answer: said so, counted not read, never a promise not kept."""
        if not late(out):
            return False
        rep.warn(f"{repo}: " + late_words(asked, out, f"so {what} was not read"))
        if not_read is not None:
            not_read.append(f"{repo} {what}")
        return True

    # G2.2: the runner's user has no admin rights and its home is closed.
    # R178 (AN ERROR IS NEVER AN ABSENCE): whether the user is there is getent's exit code (runner_user_state), never id's exit: an id that
    # could not answer is not "not there". With the user gone, nothing is tried as it, and each read skipped says so.
    ukind, uwhy = runner_user_state(host)
    gone_why = f"the user {RUNNER_USER} is not there (removed outside this tool), so nothing is tried as it"
    extra: list[str] | None = None
    if ukind == "absent":
        bad("runner user", f"the user {RUNNER_USER} is not there: {again}")
    elif ukind == "unread":
        rep.warn(f"{repo}: whether the user {RUNNER_USER} is here: not read ({uwhy})")
    else:
        rc, groups = host.run(["id", "-nG", RUNNER_USER])
        extra = sorted(set(words_of(groups)) - {RUNNER_USER}) if rc == 0 and words_of(groups) else None
        if extra is None:
            rep.warn(f"{repo}: the groups of {RUNNER_USER}: not read ({tail(groups) or f'id answered code {rc}'})")
    if extra is None:
        pass
    elif extra:
        bad("runner user", f"{RUNNER_USER} is in other groups ({', '.join(extra)}): take it out of them "
                           "(" + ", ".join(f"{C0}sudo gpasswd -d {RUNNER_USER} {shlex.quote(g)}{C1}" for g in extra) + ")")
    else:
        rep.ok(f"{repo}: {RUNNER_USER} is in its own group only, no admin rights")
    rc, mode = sudo(host, ["stat", "-c", "%a", f"/home/{RUNNER_USER}"])
    if rc != 0:
        k = stat_said(rc, mode)  # R262: sudo's refusal in either wording; sudo's unknown words or none; stat's own
        rep.warn(f"{repo}: the mode of /home/{RUNNER_USER}: " + (
            "not read" if k == "refused" else
            f"could not be read: {sudo_first(mode, rc)[:160]}" if k == "unknown" else
            f"not read: {last_line(mode)[:160] or 'nothing'}"))
    elif mode.strip(BLANKS) not in ("750", "700"):
        bad("runner home", f"/home/{RUNNER_USER} is open to others (mode {mode.strip(BLANKS)}): "
                           f"{C0}sudo chmod 750 /home/{RUNNER_USER}{C1}")
    # G2.4: its own folder and work folder.
    for path in (folder, f"{folder}/_work"):
        t = root_test(host, path)
        if t is None:
            rep.warn(f"{repo}: {path}: not read" + in_words(test_why(path)))
        elif not t and path == folder:
            bad("folder", f"the runner's folder {folder} is gone: {again}")
    # G2.8: the credential files are the runner's own, 600.
    files = [f"{folder}/.credentials", f"{folder}/.runner", f"{folder}/.credentials_rsaparams"]
    rc, out = (0, "") if ukind == "absent" else as_runner(host, ["stat", "-c", "%a %U %n"] + files)  # R128, R178
    rows = [words_of(x, 2) for x in lines_of(out) if x.strip(BLANKS)]
    if ukind == "absent":
        rep.warn(f"{repo}: the credential files: not read: {gone_why}")
    elif tardy("the credential files", "stat, asked who may read the credential files,", out):
        pass
    elif stat_said(rc, out) == "refused":  # R168: sudo's refusal is on its standard error (R262: either wording)
        rep.warn(f"{repo}: the credential files: not read")
    elif stat_said(rc, out) == "unknown":  # R262: never "not 600", never counted as a promise not kept
        rep.warn(f"{repo}: the credential files: could not be read: {sudo_first(out, rc)[:160]}")
    elif rc != 0 or len(rows) != 3 or any(r[0] != "600" or r[1] != RUNNER_USER for r in rows):
        bad("credential files", f"the runner's credential files are not 600 and its own ({tail(out, 3)}): "
                                f"{C0}sudo -u {RUNNER_USER} chmod 600 {shlex.join(files)}{C1}, or {again}")
    else:
        rep.ok(f"{repo}: the credential files are 600, owned by {RUNNER_USER}")
    # G2.9, G4.2: the boot service as written, in our slice, and the slice's limits.
    rc, out, off = service_now(host, unit)
    if tardy("the boot service", "systemctl, asked what systemd holds for the boot service,", out):
        pass
    elif off:
        bad("boot service", f"the boot service {unit or '(none recorded)'} is not as written: {', '.join(off)}: "
                            f"{again}")
    else:
        rep.ok(f"{repo}: the boot service is enabled, in {SLICE}, nice 10, restarts on failure, after the network")
    lim = mine.get("limits") or {}
    rc, sl_late, off, want_l = limits_now(host, lim)
    if lim.get("swap_kept"):  # R94: kept at setup, so a change since is a promise not kept
        kind, line = swap_cap_read(host)
        if kind != "kept":
            bad("limits", f"{line.split('. ')[0]}, though setup read it kept: {C0}setup {repo} --limits "
                          f"{lim.get('cores')},{lim.get('pct')}{C1} writes it again")
    elif lim and "MemorySwapMax" in lim:
        rep.warn(f"{repo}: {swap_cap_read(host)[1]}")
    if not lim:
        rep.warn(f"{repo}: the limits set up here: not recorded, so not compared")
    elif tardy("the limits", f"systemctl, asked what systemd holds for {SLICE},", sl_late):
        pass
    elif off:
        bad("limits", f"{SLICE}'s limits read {', '.join(off)}, not those set up ({want_l['CPUQuotaPerSecUSec']}, "
                      f"{want_l['MemoryHigh']}, {want_l['MemoryMax']}): {C0}uninstall {repo}{C1}, then {C0}setup {repo} "
                      f"--limits {lim.get('cores')},{lim.get('pct')}{C1}")
    else:
        rep.ok(f"{repo}: the limits read back: at most {plural(int(lim['cores']), 'processor')} and {lim['pct']} % of "
               f"the memory ({gb(int(lim['MemoryMax']))}), in {SLICE}")
    # G4.3, G4.4: the two job hooks, root's and read-only to the runner.
    d = hook_dir(repo)
    rc, out = sudo(host, ["stat", "-c", "%a %U", f"{d}/job-started.sh", f"{d}/job-completed.sh"])
    if tardy("the job hooks", "stat, asked who owns the job hooks,", out):
        pass
    elif stat_said(rc, out) == "refused":  # R168: sudo's refusal is on its standard error (R262: either wording)
        rep.warn(f"{repo}: the job hooks: not read")
    elif stat_said(rc, out) == "unknown":  # R262: never "not root's", never counted as a promise not kept
        rep.warn(f"{repo}: the job hooks: could not be read: {sudo_first(out, rc)[:160]}")
    elif rc != 0 or [x.strip(BLANKS) for x in lines_of(out) if x.strip(BLANKS)] != ["755 root", "755 root"]:
        bad("job hooks", f"the job hooks are not root's and read-only to the runner ({tail(out)}): {again}")
    else:
        rep.ok(f"{repo}: the job hooks are root's and read-only to the runner")
        kind, words = hooks_line(host, repo, mine)  # R307
        (rep.ok if kind == "ok" else rep.warn)(words)
        if hooks_read(host, repo, mine)[0] == "older":
            broken.append(f"{repo} the job hooks' version")
    # G4.3: the disk floor.
    free = host.disk_free(folder) if folder else None
    free = free or host.disk_free(host.home())
    if free is None:
        rep.warn(f"{repo}: free space for the work folders: not read")
    elif free[0] < DISK_FLOOR:
        bad("disk", f"only {gb(free[0])} free for the work folders, under the {gb(DISK_FLOOR)} floor: the watch holds "
                    "the runner until there is more; free some space")
    else:
        rep.ok(f"{repo}: {gb(free[0])} free for the work folders, over the {gb(DISK_FLOOR)} floor")
    # G4.5: the version, GitHub's self-update on.
    if ukind == "absent":  # R178
        rep.warn(f"could not read the runner's version: {gone_why}; GitHub's own self-update stays on")
    else:
        runner_version(host, folder, rep)
    # G4.7: never two copies.
    try:
        listeners = runner_pids(host, folder, "Runner.Listener")
    except PidsUnread as e:  # R171 (AN ERROR IS NEVER AN ABSENCE): the one-copy check not read, with what pgrep answered; never passed
        listeners = []
        rep.warn(f"{repo}: never two copies of the runner: not read ({e})")
        if not_read is not None:
            not_read.append(f"{repo} one copy")
    if len(listeners) > 1:
        bad("one copy", f"{len(listeners)} copies of the runner run ({', '.join(map(str, listeners))}): "
                        f"{C0}drain {repo} --stop{C1}, then {C0}resume {repo}{C1}")
    # G2.6, G2.7, G2.10: GitHub's side and the service, with only our labels (or our hold's).
    s, r = read_runner(gh, repo, name)
    rc, active = host.run(systemctl("is-active", unit))
    state_late = active
    active = answer_or_words(active)
    if s != 200:
        rep.warn(f"{repo}: GitHub's list of runners: not read ({answer_told(s, gh)})")  # R231
    elif r is None:
        bad("on GitHub", f"GitHub does not list {name}: {C0}setup {repo}{C1} registers it again in place")
    else:
        labels = sorted(x.get("name") for x in r.get("labels", []))
        held = bool(mine.get("held_for")) and labels == [HELD_LABEL]  # R379: from GitHub's list, never our record alone
        if mine.get("held_for") and HELD_LABEL not in labels:
            bad("the hold", f"our record says {'it may be ' if mine.get('hold_unread') else ''}held for {mine['held_for']}, "
                            f"and GitHub lists {name} with {', '.join(labels) or 'no label of ours'}, so it is not held"
                            + (f", and reads it {r.get('status') or 'with no status'}" if r.get("status") != "online" else
                               "" if active in STOPPED_WORDS else " and jobs land here")
                            + f": {C0}drain {repo}{C1} holds it, and the watch's next pass sets the record right")
        ok_labels = [HELD_LABEL] if held else sorted(mine.get("labels") or [])
        if labels != ok_labels:
            bad("labels", f"GitHub lists {name} with labels {', '.join(labels)}, not "
                          f"{', '.join(ok_labels)}" + (" (held)" if held else "") + f": {C0}drain {repo}{C1}, then "
                          f"{C0}resume {repo}{C1} puts ours back")
        if tardy("the service's state", f"systemctl, asked whether {unit} is active,", state_late):
            pass
        elif r.get("status") == "online" and active == "active":
            rep.ok(f"{repo}: both sides: GitHub lists {name} online, "
                   f"{'busy' if r.get('busy') else 'idle'}" + (f", held for {mine['held_for']}" if held else "")
                   + "; the service is active")
        elif held and active != "active":
            rep.ok(f"{repo}: held for {mine['held_for']} and stopped, as a drain leaves it: {C0}resume {repo}{C1} "
                   "starts it")
        else:
            bad("both sides", f"GitHub says {name} is {r.get('status')}; the service is {active}: "
                              f"{C0}resume {repo}{C1} starts it")
    return broken


def restore_runs_on(text: str, job_id: str, original: str) -> str | None:
    """G6.2: put one job's runs-on back as it was before `move`, by line; None when the job no longer asks for ours."""
    for job in read_workflow(text):
        if job["id"] != job_id or not job.get("runs_on_at"):
            continue
        labels = job.get("runs_on") if isinstance(job.get("runs_on"), list) else []
        if not any(x == "minions" or x.startswith("minions-") for x in labels):
            return None
        start, end = job["runs_on_at"]
        lines = yaml_lines(text, True)
        lines[start:end] = [original if original.endswith("\n") else original + "\n"]
        return "".join(lines)
    return None


def moved_lines_words(data: dict, repo: str) -> str:
    """R313 (seen 2026-12-14 on a stock guest): a stop of uninstall that GitHub answered for this repository (404 to every
    call, as for one this login cannot see) says the lines move took, from this tool's record, which stays."""
    mv = (data.get("moves") or {}).get(repo)
    if not mv:
        return ""
    return (f". The jobs move brought to this computer from {repo} are not put back yet and wait for a runner; this tool's "
            f"record keeps each line as it was before move. If this login cannot be given {repo} again, put these lines "
            f"back by hand on GitHub: {lines_before_move(mv)}")


def lines_before_move(mv: dict) -> str:
    """Each moved job's file, its name and its own line as it was before `move`, from this tool's record."""
    return "; ".join(f"{path} job {j['id']}: " + (j["runs_on"].strip(BLANKS) if j.get("runs_on") else "its line was not recorded")
                     for path, jobs in sorted((mv.get("files") or {}).items()) for j in jobs)


def put_back(gh: GitHub, host: Host, repo: str, data: dict, rep: Report) -> bool:
    """G6.2: one pull request that puts each moved runs-on back as it was before `move`. The tool never merges it.
    False: GitHub did not give or take what it needs, so the record, which alone names each line, must stay (R313)."""
    mv = (data.get("moves") or {}).get(repo)
    if not mv:
        rep.ok(f"no job of {repo} was moved by this tool: no pull request is needed")
        return True
    if mv.get("put_back_pr"):  # R313, G8.62: an uninstall that stopped after it opened one opens no second
        s, pr = gh.api("GET", f"repos/{repo}/pulls/{mv['put_back_pr']}")
        if s == 200 and (pr or {}).get("state") == "open":
            rep.need(f"read and merge pull request #{mv['put_back_pr']} yourself ({pr.get('html_url')}): it puts the moved jobs back "
                     "where they ran before; until then they wait for a runner, and no second one is opened")
            return True
        if s not in (200, 404):  # R353: it may still be open
            rep.stop(f"whether pull request #{mv['put_back_pr']}, which puts the moved jobs of {repo} back, is still open "
                     f"could not be read ({code_said(s, gh)}), so no second one is opened. " + github_next(s, repo, gh=gh))
            return False
    s, d = gh.api("GET", f"repos/{repo}")
    if s == 404:  # R313: gone, or not this login's to see: an empty list of workflows would read as "nothing to put back"
        rep.warn(f"GitHub does not show {repo} to this login (HTTP 404): it is gone, or this login may not see it, so no pull request "
                 f"puts its moved jobs back. If it is still there, put these lines back by hand: {lines_before_move(mv)}")
        return True
    base = (d or {}).get("default_branch") if s == 200 else mv.get("base")
    not_text: dict[str, str] = {}
    read = read_workflow_files(gh, repo, None, rep, not_text)
    if read is None:
        return False
    files = dict(read)
    changed, back, unknown = {}, [], []
    for path, jobs in sorted((mv.get("files") or {}).items()):
        if path in not_text:
            before = "; ".join(f"job {j['id']}: {j['runs_on'].strip(BLANKS)}" for j in jobs if j.get("runs_on")) or "not recorded"
            rep.warn(f"{path}: now {not_text[path]}, so this tool does not put its moved runs-on line back: put its "
                     f"runs-on line back by hand (before move it was, {before})")
            continue
        text = changed.get(path, files.get(path))
        if text is None:
            continue
        for j in jobs:
            if not j.get("runs_on"):
                unknown.append(f"{path} job {j['id']}")
                continue
            new = restore_runs_on(text, j["id"], j["runs_on"])
            if new is not None:
                text = new
                changed[path] = new
                back.append(f"- `{path}` job `{j['id']}`: `{j['runs_on'].strip(BLANKS)}`")
    if unknown:
        rep.warn(f"the line before move was not recorded for {', '.join(unknown)}: put it back by hand")
    if not changed:
        if not any(path in not_text for path in (mv.get("files") or {})):
            rep.ok(f"no workflow of {repo} still asks for our runner: no pull request is needed")
        return True
    body = ("This pull request puts each `runs-on` line back as it was before Windstorm Repo Minions moved it, "
            "because its runner on your computer was removed. Nothing else changes. The tool that opened it never "
            "merges it: you do. Until you merge it, those jobs wait for a runner.\n\n## Put back\n" +
            "\n".join(back) + "\n")
    # G6.7 (P1a): said before the person meets it: opening a pull request starts its own checks where they now ask.
    rep.tell(f"The pull request that puts {len(back)} job(s) back starts its own checks as soon as it is opened, as "
             "any pull request does: a job put back on GitHub's machines whose workflow starts on pull requests runs "
             "there once for it, before you merge.")
    journal(host, "put-back pull request", repo)
    pr = open_move_pr(gh, host, repo, base, changed, body, rep, PUT_BACK_PR)
    if pr is None:
        return False
    mv["put_back_pr"] = pr["number"]
    save_state(host, data)
    rep.need(f"read and merge pull request #{pr['number']} yourself ({pr['url']}): it puts {len(back)} job(s) back "
             "where they ran before; until then they wait for a runner")
    return True


def watch_off(host: Host, rep: Report) -> bool:
    """R167 (family rule 30, Linux): before `uninstall --all` removes anything, the watch's timer and service are told
    to stop and both are READ stopped (or gone). If either is not, nothing was removed: the stop says what was read of
    each and the one step as a whole command line."""
    units = (f"{WATCH_UNIT}.timer", f"{WATCH_UNIT}.service")
    for unit in units:  # R167: the stop is sent every run, file or no file
        journal(host, "stop", unit)
        sudo(host, systemctl("stop", unit))
    reads = {u: unit_read(host, u) for u in units}
    if all(r[0] in ("stopped", "gone") for r in reads.values()):
        return True
    rep.stop("the watch was told to stop and reads " + "; ".join(unit_words(u, r) for u, r in reads.items())
             + ": nothing was removed. " + unit_next(f"{WATCH_UNIT}", max(reads.values(), key=lambda r: r[0] == "unread"),
                                                     f"{C0}python3 -I {shell_word(tool_path())} uninstall --all{C1}"))
    return False


def remove_shared(host: Host, rep: Report) -> bool:
    """G6.2: the watch, the slice (stopped first, G6.5), the tool's own folders, then the runner user."""
    ok = True
    watch_here = False  # R236: whether this run found a file of the watch to remove, or both were gone before it
    for unit in (f"{WATCH_UNIT}.timer", f"{WATCH_UNIT}.service"):
        sudo(host, systemctl("stop", unit))  # R167: sent every run, file or no file, so a run again can finish
        if exists_as_root(host, unit_path(unit)):
            watch_here = True
            journal(host, "remove", unit)
            sudo(host, systemctl("disable", unit))
            sudo(host, ["rm", "-f", unit_path(unit)])
    sudo(host, systemctl("daemon-reload"))
    # R132 (seen 2026-11-24): a watch whose last pass stopped (exit 2, a repository read public) stays loaded as
    # "failed" after its file is gone, until systemd is told to forget that failure.
    for unit in (f"{WATCH_UNIT}.timer", f"{WATCH_UNIT}.service"):  # R167 (rule 30): one call, one unit
        sudo(host, systemctl("reset-failed", unit))
    for unit in (f"{WATCH_UNIT}.timer", f"{WATCH_UNIT}.service"):
        if not gone_or_stop(host, unit, rep, f"{tool_cmd()} uninstall --all"):
            return False  # R167: a unit not read gone, so this run removes nothing more
    if ok:
        rep.ok("the watch's timer and service are " + ("removed by this run" if watch_here else
                                                       "gone, as they were before this run began") + ", read back")
    if not remove_slice(host, rep):
        return False  # the user stays, so `uninstall --all` run again finishes from here (G6.4)
    # G6.10: any runner's jobs' records still here go to the person's record first; one that cannot stays.
    records_here = exists_as_root(host, RECORDS_ROOT)  # R236: read before anything in it is moved or deleted
    names = host.listdir_or_none(RECORDS_ROOT)
    bases = {os.path.basename(f.rstrip("/")) for f in known_folders(host, rep)}
    if runner_gone(host):
        # R136 (fault 2): a records folder an earlier uninstall left (it holds what the runner user did not make, the
        # person's record says) is said again from that record in the census, as it was said then; it is not taken
        # for jobs' records nobody could read, and nothing is tried in it as a user that is gone
        earlier = stayed_on_record(host, whole=True)[0]  # R222: every section, as before: nothing more is deleted
        bases = {b for b in bases if f"{RECORDS_ROOT}/{b}" not in earlier}
    if names is None:
        rep.warn(f"{RECORDS_ROOT} could not be read, so the jobs' records in it are kept where they are, not deleted")
        kept_here = [RECORDS_ROOT]
    else:
        # R136: a repository's records folder is one this tool made for a runner folder it unpacked here (by name, and a
        # folder); anything else in the records root is not this tool's, and stays
        kept_here = [x for x in (f"{RECORDS_ROOT}/{n}" for n in names if n in bases and host.isdir(f"{RECORDS_ROOT}/{n}"))
                     if not keep_jobs_record(host, x, rep)]
    # R167 (2026-11-24): the tool's copy (HOOKS_ROOT) is the one the person is told to run
    # uninstall from (the skill's own words); it goes LAST (remove_copy), so every step that stops before it names a
    # copy that is still there
    unread = []
    if kept_here == [RECORDS_ROOT]:
        targets = [SEEN_ROOT]
    else:
        targets = [f"{RECORDS_ROOT}/{n}" for n in names or [] if n in bases and host.isdir(f"{RECORDS_ROOT}/{n}")
                   and f"{RECORDS_ROOT}/{n}" not in kept_here] + [SEEN_ROOT, RECORDS_ROOT]
    rules = {p_: (k, n) for p_, k, n in leave_folders(host, rep)}
    for path in targets:
        if exists_as_root(host, path):
            journal(host, "delete", path)
            # R128: each repository's records folder is the runner user's to empty; R136: only ours, by leave_folders
            kind, names_ = rules.get(path) or ("runner", {})
            answer, what = clear_folder(host, path, kind, names_, rep)
            if answer == "stays":
                what = [w for w in what if f"{path}/{w.split(' (')[0]}" not in kept_here]  # kept by rule 6, said apart
                if what:
                    foreign_stayed(rep, path, kind, what)
            elif answer == "unread":
                unread += what
    if unread:
        rep.stop(f"could not delete {RECORDS_ROOT}: {'; '.join(unread)}. " + (settle_first() if RAN_OUT else  # R267
                 "Nothing would delete it differently on a second run. Your next step: settle what is in it first (a disk "
                 "mounted inside, or a file of another user's); then run the same command again"))
        ok = False
    else:
        stays = [p_ for p_ in (rep.stayed.get("foreign") or {}) if p_ == RECORDS_ROOT or p_.startswith(RECORDS_ROOT + "/")]
        if not records_here and not kept_here and not stays:  # R236: nothing of them was here to move or delete
            rep.ok(f"the jobs' records: none here, as {RECORDS_ROOT} was gone before this run began, read back")
            return ok and remove_runner_user(host, rep)
        rep.ok("the jobs' records are " + (f"kept where they are, not deleted: {', '.join(kept_here)}" if kept_here
                                           else f"in your record ({host.record_dir()})")
               + (f"; what is ours in {', '.join(stays)} is deleted, and it stays: it holds what "
                  f"{held_words(rep, stays, 'this tool or the runner user did not make')}, named at the end" if stays else
                  "" if kept_here else f", and {RECORDS_ROOT} is deleted"))
    return ok and remove_runner_user(host, rep)


def journal_copy_removal(host: Host) -> None:
    """R167 (answer 6): the copy's removal is journaled before the journal goes to the person's record."""
    if exists_as_root(host, HOOKS_ROOT):
        journal(host, "delete", f"{HOOKS_ROOT} (the tool's copy and the job hooks: the very last step)")


def remove_copy(host: Host, rep: Report, src: dict) -> bool:
    """R167 (2026-11-24): the tool's copy and the job hooks, the very last removal of
    `uninstall --all`: the skill tells the person to run uninstall from this copy, so nothing that may stop comes
    after it. A copy still there names itself; one not read names the clone the person set up from."""
    stays, last = [], None
    if exists_as_root(host, HOOKS_ROOT):
        # R136: only ours, by exact name (leave_folders): each runner's hook folder, then the copy and the folder
        rules = [(p_, k, n) for p_, k, n in leave_folders(host, rep) if p_ == HOOKS_ROOT or p_.startswith(HOOKS_ROOT + "/")]
        for path, kind, names in sorted(rules, key=lambda r: r[0] == HOOKS_ROOT):
            answer, what = clear_folder(host, path, kind, names, rep)
            if answer == "stays":  # the census says a folder of ours that stayed as "named on its own line"
                foreign_stayed(rep, path, kind, what)
                stays.append(path)
            elif answer == "unread" and path != HOOKS_ROOT:
                rep.stop(f"could not delete {path} (the job hooks): {'; '.join(what)}. Everything else is off. Settle "
                         "what it says, then run the same command again: it finishes a removal that was not finished")
                return False
            if path == HOOKS_ROOT:
                last = (answer, what)
    # the copy's folder is read once after its delete (clear_folder's read-back), never twice (R167's third answer)
    if last is None:
        t = root_test(host, HOOKS_ROOT)
    elif last[0] == "gone":
        t = False
    elif last[0] == "unread" and any(w.startswith("whether ") for w in last[1]):
        t = None
    else:
        t = True
    if t and stays and root_test(host, TOOL_COPY) is False:
        rep.ok(f"the tool's copy and the job hooks are deleted, the very last removal; {', '.join(stays)} "
               f"stays: it holds what {held_words(rep, stays, 'this tool did not write')}, named at the end")
        return True
    if t is None:
        rep.stop(f"whether {HOOKS_ROOT} (the tool's copy and the job hooks) is deleted could not be read: everything "
                 f"else is off. Your next step, to run it again: {copy_gone_step(src)}; it finishes here")
        return False
    if t:
        rep.stop(f"could not delete {HOOKS_ROOT} (the tool's copy and the job hooks): everything else is off. Run the "
                 "same command again: it finishes a removal that was not finished")
        return False
    if last is None:  # R236: nothing of it was there when this step began, so nothing was deleted by this run
        rep.ok(f"the tool's copy and the job hooks ({HOOKS_ROOT}) were gone before this run began, read back")
        return True
    rep.ok(f"the tool's copy and the job hooks are deleted ({HOOKS_ROOT}), the very last removal")
    return True


def copy_gone_step(src: dict) -> str:
    """R167 (2026-11-24): the step when the installed copy may be gone, as a whole command line:
    the clone setup was run from (kept by setup, R161), or this running copy when it is not the installed one. A
    plugin's version folder is never named (rule 29): Claude Code's own skill is the step. With neither known, the
    installed copy's own line, said as what to try if that copy is still there."""
    if src.get("clone"):
        return f"{C0}python3 -I {shell_word(os.path.join(src['clone'], 'scripts', 'minions.py'))} uninstall --all{C1}"
    try:  # which copy runs now is a decision: read on the disk, and never guessed where it could not be (row R324)
        here, unread = os.path.realpath(__file__), ""
    except OSError as e:
        here, unread = "", f"which copy of this tool runs now could not be read ({e.strerror or e}), so it is not named; "
    if here and not here.startswith(HOOKS_ROOT + "/") and plugin_cache_at(here) < 0:
        return f"{C0}python3 -I {shell_word(tool_path())} uninstall --all{C1}"
    if src.get("plugin"):
        return unread + f"in Claude Code, ask the skill {src['plugin']} to run its uninstall --all (from the plugin's own folder)"
    return unread + f"{C0}python3 -I {shell_word(TOOL_COPY)} uninstall --all{C1}, if that copy is still there"


PUBLIC_TMP = ("/tmp", "/var/tmp", "/dev/shm")  # the places any user can write outside its home


def remove_runner_user(host: Host, rep: Report) -> bool:
    """R130 (rule 28, the last uninstall): nothing of the runner user outlives it, and a later user of the same name
    inherits nothing. In order: the service is stopped (before this); no process of that user alive (a job's sleep
    hold named as such; the rest ended by that user's id, as that user); its crontab and at jobs off; linger off; what
    it owns in the places anyone can write deleted AS that user, never by root; its home emptied of what it made, as
    that user; then userdel WITHOUT -r, and the home removed by rmdir only when it is empty (R136, 2026-11-25). Each
    read back; what could not be removed is named, never said gone (rule 6)."""
    kind, uid = runner_user_state(host)
    if kind == "unread":
        rep.stop(f"could not read whether the user {RUNNER_USER} is on this computer ({uid}): the user is not "
                 f"deleted. Your next step: settle what it says first ({C0}getent passwd "
                 f"{RUNNER_USER}{C1} answers 0 with its line, or 2 when it is not there); then run the same command again")
        return False
    home = f"/home/{RUNNER_USER}"
    if kind == "absent":
        # R167 (2026-11-24): the user reads absent and its home is there. Nothing is tried as
        # it, and nothing inside its home is deleted (rule 28: no root delete in its place); the leave goes on to its
        # end, and the home is named as what stayed, with why and the one whole command (rule 8, rule 7).
        found, unread = left_schedules(host)  # change 4: named as what stayed, never deleted as a gone user's
        if found or unread:
            rep.stayed["schedules"], rep.stayed["schedules_unread"] = found, unread
            rep.warn(schedules_stayed(found, unread))
        t = root_test(host, home)
        if t and kept_home_made(host):
            # R136: a home this tool's own userdel left (its record says so) is removed when it is empty: rmdir, on
            # the folder in /home itself, follows nothing and removes nothing in it (a second run after a cut one)
            sudo(host, ["rmdir", home])
            t = root_test(host, home)
        if t is False:
            known = load_state(host)
            made, left_ = known.pop("runner_user_made", None), known.pop("runner_home_left", None)
            if made or left_:
                save_state(host, known)
            rep.ok(f"the user {RUNNER_USER} and its home are not on this computer, read back")
            return True
        rep.stayed["home"] = kept_home_why(host)  # change 2: what stayed carries its own why
        rep.stayed["home_made"] = kept_home_said_made(host)
        if t and (load_state(host).get("runner_home_left") or home_on_record(host)):
            # R136: named with why, no command; a leave, not a warn. The record says so: the state, or (uninstall --all
            # deletes the state) left-behind.txt in the person's record (the owner's fault 2)
            rep.stayed["home_left"] = True  # the census reads it here: uninstall --all deletes the state before it
            hand_home_to_root(host, rep)  # item 5: a run cut after userdel left the home's own folder of that number
            rep.ok(f"the folder {home} stays: {rep.stayed['home']}")
            return True
        rep.warn(f"the folder {home} stayed" + ("" if t else " (whether it is there could not be read, so it is "
                                                     "named, never taken for gone)")
                 + f": {rep.stayed['home']}. It is yours. {kept_home_next(host, made=rep.stayed['home_made'])}")
        return True
    if kind == "there":
        if begun_user(host, load_state(host)) == "not known":  # R301: named and asked, never removed by this tool
            rep.need(f"say whether the user {RUNNER_USER} is this tool's: it is left as it is."
                     + begun_user_words(host) + " If you know that nobody else made it, its step is yours: "
                     f"{C0}sudo userdel {RUNNER_USER}{C1}. Its home, /home/{RUNNER_USER}, then stays, with anything in it or "
                     "mounted in it: yours to look at", blocks=False)
            rep.stayed["user"] = "begun"
            return True
        if not load_state(host).get("runner_user_made"):  # R129 (rule 28): never a user this tool did not make
            rep.ok(f"the user {RUNNER_USER} is left as it is: this tool's record here does not name it as one this "
                   "tool made, and this tool never removes a user its record does not show it made (named in the census)")
            rep.stayed["user"] = True  # R136 (rule 8): a foreign thing does not stop a leave
            return True
        if not end_runner_users_processes(host, rep):
            return False
        left, tardy = [], []  # R266: a read with no answer is never said as a thing that could not be removed
        if host.which("crontab"):
            journal(host, "crontab off", RUNNER_USER)
            sudo(host, ["crontab", "-r", "-u", RUNNER_USER])
            rc, out = sudo(host, ["crontab", "-l", "-u", RUNNER_USER])
            if late(out):
                tardy.append(late_words("crontab, asked whether its crontab is off,", out, "so that was not read"))
            elif rc == 0 or "no crontab" not in said(out).lower():  # R168: crontab says so on its standard error
                left.append(f"its crontab ({tail(out) or 'still listed'})")
        if host.which("atq"):
            rc, out = sudo(host, ["atq"])
            jobs = [words_of(x)[0] for x in lines_of(out) if words_of(x) and words_of(x)[-1] == RUNNER_USER]
            if rc != 0:  # R167: an answer that is not atq's list is not "no at job"
                left.append(f"its at jobs (could not be read: {code_words('atq', rc, out, tail(out))})")
            elif jobs:
                journal(host, "at jobs off", f"{RUNNER_USER}: {', '.join(jobs)}")
                sudo(host, ["atrm", *jobs])
                rc, out = sudo(host, ["atq"])
                still = [words_of(x)[0] for x in lines_of(out) if words_of(x) and words_of(x)[-1] == RUNNER_USER]
                if rc != 0:
                    left.append(f"its at jobs {', '.join(jobs)} (whether they are off could not be read: "
                                f"{code_words('atq', rc, out, tail(out))})")
                elif still:
                    left.append(f"its at jobs {', '.join(still)}")
        linger = f"/var/lib/systemd/linger/{RUNNER_USER}"
        if exists_as_root(host, linger):
            journal(host, "linger off", RUNNER_USER)
            sudo(host, ["loginctl", "disable-linger", RUNNER_USER])
            if exists_as_root(host, linger):
                left.append("its linger")
        if mounts_stop(host, rep, [], public=True):  # R309: right before the delete
            return False
        journal(host, "delete", f"what {RUNNER_USER} owns in {', '.join(PUBLIC_TMP)} (as {RUNNER_USER})")
        give_rights_back(host, list(PUBLIC_TMP))  # R136 (fault 1): its own read-only folders there too, as itself
        as_runner(host, ["find", *PUBLIC_TMP, "-xdev", "-user", RUNNER_USER, "-delete"])
        # R136 (the owner's word 2026-11-25): another program's file that is gone before find reads it is no error in a
        # place every program writes all day (-ignore_readdir_race); every other error of the walk still is
        rc, out = as_runner(host, ["find", *PUBLIC_TMP, "-ignore_readdir_race", "-xdev", "-user", RUNNER_USER,
                                   "-print0"])  # item 4: NUL
        files = [x for x in nul_items(out) if x.startswith(tuple(t + "/" for t in PUBLIC_TMP))]
        rep.stayed["public_listed"] = files  # R136 (change 2): the census says what root's walk found beyond this list
        # R167: find exits 1 when a folder it may not enter was met (systemd's private folders in /tmp, on any stock
        # system), and still lists the rest; any other exit is not a list
        if rc not in (0, 1):
            left.append(f"its files in {', '.join(PUBLIC_TMP)} (could not be read: "
                        f"{code_words('find', rc, out, tail(out))})")
        elif files:
            # R136 (the owner's ruling 2026-11-25, item 2): what stayed only because of a thing that is not the
            # runner user's stays, named, and is handed to root after userdel; anything else is the third answer
            held, unheld, unread = public_held(host, files)
            if unread:
                left.append(unread)
            elif unheld:
                left.append(f"its files {', '.join(unheld[:5])}" + (f" and {len(unheld) - 5} more" if len(unheld) > 5
                                                                    else ""))
            else:
                rep.stayed["public"] = held
        if left or tardy:
            why = ([f"{'; '.join(left)} could not be removed"] if left else []) + tardy
            rep.stop(f"the user {RUNNER_USER} is not deleted: {'; '.join(why)}. "
                     + (settle_first("run the same command again: it finishes from here") if tardy else
                        "Settle what it says, then run the same command again: it finishes from here"))
            return False
        rep.ok(f"nothing of {RUNNER_USER} is left running or scheduled: no process, no crontab, no at job, no linger, "
               + (f"no file of it in {', '.join(PUBLIC_TMP)}" if not rep.stayed.get("public") else
                  f"no file of it in {', '.join(PUBLIC_TMP)} but what holds, or sits in, a thing it did not make "
                  "(named at the end)") + ", read back")
        # R128 (rule 28): the home is the runner user's to empty (as that user, following no link); userdel -r then
        # removes an empty folder, so root deletes nothing a job could have placed or re-pointed.
        journal(host, "delete", f"/home/{RUNNER_USER}'s contents (as {RUNNER_USER})")
        # R136 (the owner's word 2026-11-25): only what the runner user owns, as that user, one file system, no link
        # followed; what it did not make stays, and the home with it. The user is deleted WITHOUT its home: root
        # deletes nothing in it, and removes the home only when it is empty.
        answer, what = clear_folder(host, home, "runner", {}, rep)
        if answer == "unread":
            rep.stop(f"the user {RUNNER_USER} is not deleted: {'; '.join(what)}. Settle what it says, then run the same "
                     "command again: it finishes from here")
            return False
        if answer == "stays":
            foreign_stayed(rep, home, "runner", what)
        # R136 (the owner's item 5, 2026-11-25): what stayed is handed to root BEFORE userdel: every process of the user
        # is ended by now, and what is handed stays anyway; so no run cut here leaves a thing owned by a number no user
        # has. A hand not read back as done is a stop, and the user is not deleted.
        journal(host, "to root", f"what of {RUNNER_USER}'s stayed (its number {uid})")
        failed = hand_to_root(host, uid, rep)
        if failed:
            rep.stop(f"the user {RUNNER_USER} is not deleted: {'; '.join(failed)}. Settle what it says, then run the "
                     "same command again: it finishes from here")
            return False
        if answer == "stays":  # item 5: a run cut after userdel finds in the record that this home stays, and why
            known = load_state(host)
            known["runner_home_left"] = True
            save_state(host, known)
        journal(host, "userdel", RUNNER_USER)
        _, said_userdel = sudo(host, ["userdel", RUNNER_USER])
        if runner_user_state(host)[0] == "absent":
            if answer != "stays":
                sudo(host, ["rmdir", home])  # empty: as that user left it
            else:
                hand_home_to_root(host, rep)
    after = runner_user_state(host)[0]
    if after != "absent":
        rep.stop(f"the user {RUNNER_USER} is " + ("still there after userdel" if after == "there" else
                                               "not read after userdel") +
                 " (userdel answered: " + (last_line(said_userdel)[:160] or "nothing") + "). Your next step: settle "
                 "what userdel said first; then run the same command again")
        return False
    if exists_as_root(host, home) and home in (rep.stayed.get("foreign") or {}):  # R136: named with what it holds
        known = load_state(host)
        known.pop("runner_user_made", None)
        known["runner_home_left"] = True  # the next run says, from the record, how this home came to stay
        save_state(host, known)
        rep.ok(f"the user {RUNNER_USER} is deleted, read back; its home {home} stays: it holds what the runner user did "
               "not make (named at the end), and root deletes nothing in it")
        return True
    if exists_as_root(host, home):  # R136's third answer: emptied of all of it, and still not deleted (or not read)
        rep.stop(f"the user {RUNNER_USER} is deleted, read back; its home {home} held nothing left of anyone and could "
                 "not be deleted (or whether it is gone could not be read), read back after rmdir. Settle what it says, "
                 f"then run {C0}uninstall --all{C1}: it finishes from here")  # runner_user_made stays: the next run's rmdir
        return False
    known = load_state(host)
    if known.pop("runner_user_made", None):  # R129: a later user of this name is not ours unless this tool makes it
        save_state(host, known)
    rep.ok(f"the user {RUNNER_USER} and its home are deleted, read back")
    return True


def public_held(host: Host, listed: list[str]) -> tuple[list[tuple[str, str]], list[str], str]:
    """R136 (item 2): of what the runner user still owns in /tmp, /var/tmp and /dev/shm after its delete, what stayed
    only because of a thing that is not its own: a folder of its own that holds such a thing (or holds a folder that
    does), or a thing of its own in a folder of someone else's, which it may not write. Read as the runner user, one
    level each, following nothing. Answers (held, each with why), the rest (the third answer), and why it could not
    be read (find's code other than 0 or 1)."""
    listed = sorted(set(listed))
    parents = sorted({os.path.dirname(p_) for p_ in listed} - set(PUBLIC_TMP))
    owners = {}
    if parents:  # item 4: each record ends with a NUL
        rc, out = as_runner(host, ["find", *parents, "-maxdepth", "0", "-printf", "%u\t%p\\0"])
        if rc not in (0, 1):
            return [], [], f"whose folders hold its files in {', '.join(PUBLIC_TMP)} (could not be read: " \
                           f"{code_words('find', rc, out, tail(out))})"
        owners = {w[1]: w[0] for w in (x.split("\t", 1) for x in nul_items(out)) if len(w) == 2}
    rc, out = as_runner(host, ["find", *listed, "-mindepth", "1", "-maxdepth", "1", "!", "-user", RUNNER_USER,
                               "-printf", "%h\\0"])
    if rc not in (0, 1):
        return [], [], f"what its folders in {', '.join(PUBLIC_TMP)} hold (could not be read: " \
                       f"{code_words('find', rc, out, tail(out))})"
    holds = set(nul_items(out))
    why = {}
    for p_ in listed:
        d = os.path.dirname(p_)
        if p_ in holds:
            why[p_] = "a folder of the runner user's that holds what it did not make"
        elif d not in PUBLIC_TMP and owners.get(d) not in (None, RUNNER_USER):
            why[p_] = f"the runner user's, in a folder of {owners[d]}'s, which it may not write"
    for p_ in sorted(listed, key=lambda x: -x.count("/")):  # a folder of its own holding a held thing is held too
        if p_ not in why and any(q.startswith(p_ + "/") for q in why):
            why[p_] = "a folder of the runner user's that holds what stayed"
    return sorted(why.items()), [p_ for p_ in listed if p_ not in why], ""


# R136 (the owner's decision, 2026-11-25): find's own line for a thing it had just read in its parent's list and that
# was no longer there when it came to it, as GNU find 4.9.0 prints it: the name it was called by, the path in the
# quotes of its language setting (curly in the tool's C.UTF-8, R172; straight in plain C, which a sudo may hand it),
# then the words of that error, which end the line. A line feed in a name is printed as backslash-n, so one error is
# one line. Seen (vm/run64, 2026-11-25): with -ignore_readdir_race, a FOLDER another program deleted still gives this
# line and code 1 (50 of 300 walks), every walk's list exact; findutils mended it after 4.10.0 (bug #45930).
FIND_GONE = re.compile(r"find: (?:‘(.*)’|'(.*)'): No such file or directory")


def gone_only(err: str, tops: list[str]) -> int:
    """R136: how many things of other programs find met gone while root's walk ran, when EVERY line find wrote is its
    own line for such a thing below one of the walked tops (anchored at both ends); 0 when find wrote no line of its
    own or any line is another (Permission denied, another language, a top itself not there). A line of sudo's own
    ("sudo: ...", R167/R168: a warning is not part of the answer) is passed over and never counted as find's. The
    path in a line is only matched: nothing is deleted, handed or looked up from it."""
    lines = [x for x in lines_of(err) if x and not x.startswith("sudo: ")]
    for x in lines:
        m = FIND_GONE.fullmatch(x)
        p = m and (m.group(1) if m.group(1) is not None else m.group(2))
        if not p or not p.startswith(tuple(t + "/" for t in tops)):
            return 0
    return len(lines)


def hand_to_root(host: Host, uid: str, rep: Report) -> list[str]:
    """R136 (condition 4; the owner's items 2, 5 and fault 3, 2026-11-25): before userdel, so nothing that stays is left
    owned by the runner user's number, which a later account could be given, each such thing is handed to root. Below
    the home (not the home's own folder: hand_home_to_root), the records root and each folder that stayed: find -xdev,
    following no link, and chown -h by -execdir, which hands chown the name in its own folder, never a whole path through
    folders another user may own. In the public places: one walk from each of their own tops (the owner's change 2).
    Each hand is read back (a link is handed itself, never followed); what is still of that number is answered, and
    the caller does not delete the user. Answers what failed, [] when none did."""
    if not uid or not uid.isdigit():
        return [f"its number could not be read ({uid or 'nothing'}), so nothing of it could be handed to root"]
    home = f"/home/{RUNNER_USER}"
    handed, failed = dict(rep.stayed.get("handed") or {}), []  # set only when something was (the last line reads it)
    stayed = sorted(rep.stayed.get("foreign") or {}, key=len, reverse=True)  # each handed thing is counted in the
    tops = sorted(set(stayed).union({home, RECORDS_ROOT}))                      # deepest folder that stayed around it
    tops = [t for t in tops if not any(t.startswith(o + "/") for o in tops if o != t)]  # each walked once
    for path in tops:
        if root_test(host, path) is False:
            continue
        inner = ["-mindepth", "1"] if path == home else []
        rc, out = sudo(host, ["find", path, "-xdev", *inner, "-uid", uid, "-print0", "-execdir", "chown", "-h",
                              "root:root", "{}", "+"])
        got = [x for x in nul_items(out) if x == path or x.startswith(path + "/")]
        rc2, still = sudo(host, ["find", path, "-xdev", *inner, "-uid", uid, "-print0"])
        left = nul_items(still)
        if rc2 != 0:
            failed.append(f"whether what of its stayed in {path} is handed to root could not be read ("
                          f"{code_words('find', rc2, still, tail(still))})")
        elif left:
            failed.append(f"{plural(len(left), 'thing')} of its in {path} could not be handed to root ("
                          f"{code_words('find', rc, out, tail(out))})")
        else:
            for x in got:
                at = next((f for f in stayed if x == f or x.startswith(f + "/")), path)
                handed[at] = handed.get(at, 0) + 1
    # R136 (the owner's change 2, 2026-11-25): the public places are walked from their own tops, root's folders, one
    # walk each, one file system, no link followed: below a start, find opens each folder by its name from its parent's
    # own handle, without following a link, and -execdir runs chown from that handle; so no path root hands chown
    # passes through a folder of another user's (a start path given by name would, by a second open the trace showed).
    # What is of the runner user's number there is handed (a link itself, never its target); nothing is deleted and
    # nothing of another number changed; read back by the same walk with no -execdir.
    tops_ = [t for t in PUBLIC_TMP if root_test(host, t)]
    if tops_:
        rc, out = sudo(host, ["find", *tops_, "-ignore_readdir_race", "-xdev", "-uid", uid, "-print0", "-execdir",
                              "chown", "-h", "root:root", "{}", "+"])
        gave = [x for x in nul_items(out) if x.startswith(tuple(t + "/" for t in tops_))]
        rc2, still = sudo(host, ["find", *tops_, "-ignore_readdir_race", "-xdev", "-uid", uid, "-print0"])
        left = [x for x in nul_items(still) if x.startswith(tuple(t + "/" for t in tops_))]
        # R136 (the owner's decision): code 1 with only find's own "not there" lines below a walked top is root's
        # answer "no" for those things, not "could not be read": the walk's list is taken as read, and said. Not
        # caught by any road: a thing moved while the walk runs is missed with no line ("what the walk met").
        gone = gone_only(getattr(still, "err", ""), tops_) if rc2 == 1 else 0
        if rc2 != 0 and not gone:
            # find's own words name the path it could not read (not seen: a mount in /tmp that root itself may not
            # enter, a FUSE one of another user; a sudo that hands find another language stops here too)
            failed.append(f"whether its things in {', '.join(tops_)} are handed to root could not be read ("
                          f"{code_words('find', rc2, still, tail(said(still).replace(chr(0), chr(10))))})")
        elif left:
            more = f" and {len(left) - LEFT_ON_SCREEN} more" if len(left) > LEFT_ON_SCREEN else ""
            failed.append(f"its things {', '.join(plain(x)[0] for x in left[:LEFT_ON_SCREEN])}{more} in "
                          f"{', '.join(tops_)} could not be handed to root ("
                          f"{code_words('find', rc, out, tail(out))})")
        else:
            listed = set(rep.stayed.get("public_listed") or [])
            rep.stayed["public_handed"] = gave
            rep.stayed["public_unlisted"] = [x for x in gave if x not in listed]
            if gone:
                rep.stayed["public_gone"] = gone
    if handed:
        rep.stayed["handed"] = handed
    return failed


def hand_home_to_root(host: Host, rep: Report) -> None:
    """R136 (the owner's item 5): the runner user's home, when it stays, is its own folder of that user's number until
    userdel; after it, root takes it by the number having no user (-nouser), the home's own folder only (-maxdepth 0,
    a folder in /home, which no job can replace). Run again by any later run that finds that home, so a run cut between
    userdel and this finishes. Not read back as root's: named in the census, never silent."""
    home = f"/home/{RUNNER_USER}"
    _, got = sudo(host, ["find", home, "-maxdepth", "0", "-nouser", "-print0", "-execdir", "chown", "-h", "root:root",
                         "{}", "+"])
    if home in nul_items(got):
        rep.stayed["handed"] = {**(rep.stayed.get("handed") or {}), home: (rep.stayed.get("handed") or {}).get(home, 0) + 1}
    rc, out = sudo(host, ["find", home, "-maxdepth", "0", "-nouser", "-print0"])
    if rc != 0 or nul_items(out):
        rep.stayed["home_not_handed"] = (("whether its own folder is handed to root was not read" if late(out) else  # R267
                                           "its own folder could not be handed to root") + (
            f" ({code_words('find', rc, out, tail(out))})" if rc != 0 else ", read back"))


def pids_list_or_none(host: Host) -> list[str] | None:
    """The runner user's processes: the list, or None when pgrep could not answer (R167)."""
    try:
        return runner_pgrep(host)
    except PidsUnread:
        return None


def end_runner_users_processes(host: Host, rep: Report) -> bool:
    """R130: every process of the runner user ended, read back. A job's sleep hold is named as one (R91); the rest is
    a job's too (the user is this tool's own), and is ended by that user's id: `kill -KILL -1` run AS that user, which
    reaches every process of it and nothing of anyone else's."""
    try:  # R167: pgrep's exit is read: 0 the list, 1 none, anything else could not be read
        left = runner_pgrep(host)
    except PidsUnread as e:
        rep.stop(f"whether processes of {RUNNER_USER} run could not be read ({e}): the user is not deleted. "
                 + settle_first())
        return False
    ours = our_leftover_holds(host, left)
    if ours:  # R91: a job's sleep hold left behind (a service stopped mid-job): ours, so ended here, by exact PID
        journal(host, "end", f"leftover sleep holds of ours: {', '.join(ours)}")
        as_runner(host, ["kill", "-TERM", *ours])  # R128: as the runner user
        for _ in range(25):
            left = pids_list_or_none(host)
            if left is None or not set(ours) & set(left):
                break
            host.sleep(0.2)
        if left is None:
            rep.stop(f"whether a job's sleep hold ({', '.join(ours)}) is ended could not be read: the user is not "
                     "deleted. " + settle_first())
            return False
        rep.ok(f"a job's sleep hold left behind by a stopped service ({', '.join(ours)}) is ended")
    if left:
        what = ", ".join(f"{x} ({(host.read(f'/proc/{x}/comm') or '?').strip(BLANKS)})" for x in left)
        journal(host, "end", f"processes of {RUNNER_USER} left by its jobs: {what}")
        for _ in range(3):
            as_runner(host, ["kill", "-KILL", "-1"])
            for _ in range(10):
                left = pids_list_or_none(host)
                if left is None:
                    rep.stop(f"whether processes of {RUNNER_USER} still run could not be read: the user is not "
                             "deleted. " + settle_first())
                    return False
                if not left:
                    break
                host.sleep(0.2)
            if not left:
                break
        if left:
            what = ", ".join(f"{x} ({(host.read(f'/proc/{x}/comm') or '?').strip(BLANKS)})" for x in left)
            rep.stop(f"processes of {RUNNER_USER} still run after being ended with SIGKILL: {what}. The user is not "
                     "deleted. " + came_back("its processes", "a process that outlives SIGKILL is waiting on a disk or the "
                                             "network, and most end within a minute", "the disk or the network share "
                                             "it waits on must answer or be unmounted; then run the same command again"))
            return False
        rep.ok(f"processes of {RUNNER_USER} left by its jobs ({what}) are ended, read back")
    return True


def sudo_first(out: str, rc: int | None = None) -> str:
    """R262: sudo's own first line of a step it did not run (the line this tool adds after it is not sudo's); with no
    words at all, the exit alone."""
    return next((x.strip(BLANKS) for x in lines_of(said(out)) if x.strip(BLANKS)), "") or (
        f"exit {rc}, and no words" if rc is not None else "nothing")


def stat_said(rc: int, out: str) -> str:
    """R262: sudo_answer's word for a `stat` run by `sudo -n`. stat writes a line for every file it cannot read, so a
    non-zero exit with no words at all is not stat's answer (sudo, or what stopped it, said nothing): "unknown", said
    as could not be read, never as a verdict on the files."""
    k = getattr(out, "sudo_said", "")
    return "unknown" if rc != 0 and not k and not said(out).strip(BLANKS) else k


def last_line(out: str) -> str:
    """R168: the line shown for a refusal: the program's own last line, both streams read (a warning written before
    the command ran, as sudo's, comes first and is not the one shown)."""
    return next((x.strip(BLANKS) for x in reversed(lines_of(said(out))) if x.strip(BLANKS)), "")


def answer_or_words(out: str) -> str:
    """R168 (2026-11-24, words lost): a program's answer for a line the person reads; where it gave none
    on standard output, "not read" with its own last line (its refusal is on standard error), never "not read" alone."""
    return out.strip(BLANKS) or ("not read: " + (last_line(out)[:160] or "nothing"))


def first_words(rc: int, out: str) -> str:
    if late(out):  # R266: a systemctl that gave no answer is said so, never as a code it answered
        return late_words("systemctl", out, "so it gave no answer to read")
    return f"systemctl answered code {rc}: " + (last_line(out)[:160] or "nothing")


def slice_running_units(host: Host) -> tuple[list[str] | None, str]:
    """R167 (2026-11-24; rule 30): a stop of the slice ends every unit in it, a job too. So its
    own units are read first: the list of those that read running, or None and why when that could not be read.
    Its units are systemd's own list of them (SliceOf, seen on systemd 255; an older systemd that does not know it
    prints nothing for it) and every unit of our names whose Slice= is ours (a runner whose record was lost)."""
    rc, out = host.run(systemctl("show", SLICE, "-p", "SliceOf"))
    if rc != 0:
        return None, f"the units in {SLICE} could not be read ({first_words(rc, out)})"
    inside = {u for x in lines_of(out) if x.startswith("SliceOf=") for u in words_of(x[len("SliceOf="):])}
    rc, out = host.run(systemctl("list-units", "--all", "--plain", "--no-legend", "actions.runner.*", "minions*"))
    if rc != 0:
        return None, f"systemd's units of ours could not be listed ({first_words(rc, out)})"
    for u in sorted({words_of(x)[0] for x in lines_of(out) if x.strip(BLANKS) and not x.startswith("0 ")} - {SLICE} - inside):
        rc, got = host.run(systemctl("show", u, "-p", "Slice"))
        named = [x[len("Slice="):].strip(BLANKS) for x in lines_of(got) if x.startswith("Slice=")]
        if rc != 0 or not named:
            return None, f"which slice {u} is in could not be read ({first_words(rc, got)})"
        if named[0] == SLICE:
            inside.add(u)
    running = []
    for u in sorted(inside):
        kind, what = unit_read(host, u)
        if kind == "unread":
            return None, f"{u} could not be read ({what})"
        if kind == "running":
            running.append(f"{u} ({what})")
    return running, ""


def remove_slice(host: Host, rep: Report) -> bool:
    """G6.5: a slice whose file is deleted stays loaded and active after a reload until it is stopped; so stop it
    first, then delete the file, reload, and read back that it is gone. R167 (rule 30): a stop that would end a
    running job is never sent: the slice's own units are read first, and while one reads running it is not stopped."""
    path = unit_path(SLICE)
    running, why = slice_running_units(host)
    if running is None:
        rep.stop(f"{why}: {SLICE} is not stopped, as its stop would end whatever runs in it, and its file is not "
                 "deleted. " + settle_first(f"{C0}python3 -I {shell_word(tool_path())} uninstall --all{C1}"))
        return False
    if running:
        rep.stop(f"{SLICE} still holds {', '.join(running)}: it is not stopped, as its stop would end what runs there "
                 f"(a job of yours too), and its file is not deleted. Your next step, once no job of yours runs on it "
                 f"(GitHub shows that runner idle or gone): stop that service yourself; then "
                 f"{C0}python3 -I {shell_word(tool_path())} uninstall --all{C1} finishes")
        return False
    # R236: read before anything is sent, so the last line says whether this run removed it or it was gone before
    before = "gone" if unit_read(host, SLICE)[0] == "gone" and exists_as_root(host, path) is False else "here"
    journal(host, "stop", SLICE)
    sudo(host, systemctl("stop", SLICE))
    read = unit_read(host, SLICE)  # R167 (rule 30): read stopped before its file is deleted
    if read[0] not in ("stopped", "gone"):
        rep.stop(f"{SLICE} was told to stop and reads {unit_words(SLICE, read)}: its file was not deleted. "
                 + unit_next(SLICE, read, f"{C0}python3 -I {shell_word(tool_path())} uninstall --all{C1}"))
        return False
    if exists_as_root(host, path):
        journal(host, "delete", path)
        sudo(host, ["rm", "-f", path])
    sudo(host, systemctl("daemon-reload"))
    read = unit_read(host, SLICE)
    if read[0] == "unread":
        rep.stop(f"whether {SLICE} is gone could not be read ({read[1]}). "
                 + settle_first(f"{C0}python3 -I {shell_word(tool_path())} uninstall --all{C1}"))
        return False
    if read[0] != "gone":
        rep.stop(f"{SLICE} is still loaded or active after its removal ({unit_words(SLICE, read)}). "
                 + unit_next(SLICE, read, "run the same command again"))
        return False
    rep.ok(f"{SLICE} was gone before this run began (no file, nothing loaded), read back" if before == "gone" else
           f"{SLICE} was stopped before its file was deleted, and is gone, read back")
    return True


def census(gh: GitHub, host: Host, repos: list[str], everything: bool, rep: Report,
           state_left: bool | str | None = None, skill_folder: dict | None = None, packages: dict | None = None) -> None:
    """G6.3, INV6: what is left, each "none" or named. With --all every line should read none."""
    unread: list[str] = []

    def line(what: str, found: list[str], kept_why: str = "", start: int | None = None) -> None:
        missed = unread[start:] if start is not None else []
        if missed:  # R71: not read is a third answer, never "none"
            slow = [f"{x} ({test_why(x)})" for x in missed if test_why(x)]  # R267: late, not a closed sudo
            missed = [x for x in missed if not test_why(x)]
            parts = ([", ".join(found)] if found else []) + ([f"not read: {', '.join(slow)}"] if slow else [])
            if not missed:
                rep.warn(f"census: {what}: {'; '.join(parts)}")
                return
            rep.warn(f"census: {what}: " + "".join(f"{x}; " for x in parts) + "not read, because admin "
                     f"rights are not open in this terminal: {', '.join(missed)} (the same command run in your own "
                     "terminal asks for the password and reads them)")
        elif not found:
            rep.ok(f"census: {what}: none")
        elif kept_why:
            rep.ok(f"census: {what}: {', '.join(found)} ({kept_why})")
        else:
            rep.warn(f"census: {what}: {', '.join(found)}")
    for repo in repos:
        s, d = gh.api("GET", f"repos/{repo}/actions/runners?per_page=100")
        if s != 200:
            rep.warn(f"census: runners on GitHub for {repo}: not read ({answer_told(s, gh)})")  # R231
        else:
            names = [r.get("name") for r in d.get("runners", [])]
            line(f"runners on GitHub for {repo}", [f"{n} (not ours)" if not n.startswith("minions-") else n
                                                   for n in names])
    def there(path: str) -> bool:
        t = root_test(host, path)
        if t is None:
            unread.append(path)
        return bool(t)
    rc, out = host.run(systemctl("list-units", "--all", "--plain", "--no-legend", "actions.runner.*", "minions*"))
    units = sorted({words_of(x)[0] for x in lines_of(out) if x.strip(BLANKS) and not x.startswith("0 ")}) if rc == 0 else []
    list_late = late_words("systemctl, asked for systemd's loaded units of ours,", out, "so they were not read") \
        if late(out) else ""  # R266: never "runner services: none" from a list that gave no answer
    if list_late:
        rep.warn(f"census: {list_late}")
    elif rc != 0:  # R167: a list systemd did not give is not "none"
        rep.warn(f"census: systemd's units of ours: not read ({code_words('systemctl', rc, out, tail(out))})")
    files_u, why_u = own_unit_files(host)  # R210: a unit not loaded is still named by its file
    if files_u is None:
        rep.warn(f"census: systemd's unit files of this tool's naming form: not read ({why_u})")
    units = sorted(set(units).union(u for u in files_u or [] if re.fullmatch(OWN_UNIT, u)))
    mark = len(unread)
    files = [u for u in ("minions.slice", f"{WATCH_UNIT}.timer", f"{WATCH_UNIT}.service")
             if there(unit_path(u))]
    shared = {SLICE, f"{WATCH_UNIT}.timer", f"{WATCH_UNIT}.service"}
    # R78 (G1.12): a runner service that runs as neither our runner user nor the person is counted, never named,
    # as look does; and the slice is said to be kept for other runners only when runners of ours are left.
    # G1.16, rule 18: only this tool's own (run as its runner user) are named; the person's own are counted.
    named, yours, others, whose = [], 0, 0, ""
    for u in (u for u in units if u.startswith("actions.runner.")):
        urc, who = host.run(systemctl("show", "-p", "User", "--value", u))
        if urc == 0 and who.strip(BLANKS) == RUNNER_USER or re.fullmatch(OWN_UNIT, u):
            named.append(u)  # R210: one of this tool's naming form is named, never counted as another person's
        elif late(who):  # R267: as whom it runs was not read: never counted as another person's
            whose = late_words("systemctl, asked as whom a runner service runs,", who, "so that one is not counted")
        elif urc == 0 and who.strip(BLANKS) == host.user():
            yours += 1
        else:
            others += 1
    files_none = "" if files_u is None else "; of their unit files, none is of this tool's naming form"
    if list_late and not named:
        rep.warn(f"census: runner services: not counted whole: {list_late}{files_none}")
    elif rc != 0 and not named:  # R272: a list systemd did not give is never "none" in this line either
        rep.warn(f"census: runner services: could not be read ("
                 f"{code_words('systemctl', rc, out, tail(out))}){files_none}")
    elif named or not (others or yours or whose):
        line("runner services", named)
    if whose:
        rep.warn(f"census: runner services: not counted whole: {whose}")
    if yours:
        rep.ok(f"census: {plural(yours, 'runner service')} of yours here that this tool did not make (kept; not "
               "named: their names may be your projects')")
    if others:
        rep.warn(f"census: {plural(others, 'runner service')} here not running as you or as {RUNNER_USER} "
                 "(not named: they may be another person's; this tool did not make them)")
    ours_left = bool(load_state(host).get("runners"))
    line("the slice and the watch (scheduled checks)", sorted(set(u for u in units if u in shared) | set(files)),
         "" if everything else (f"kept for this tool's other runners here; {C0}uninstall --all{C1} takes them" if ours_left
                                else f"kept until {C0}uninstall --all{C1}, which takes them"), mark)
    ukind, uwords = runner_user_state(host)  # R172: getent's exit code; not read is said so, never "none"
    rc = 0 if ukind == "there" else 1
    theirs = rc == 0 and rep.stayed.get("user")  # R136 (rule 8): a user this tool did not make stays, as the person's
    if ukind == "unread":
        rep.warn(f"census: the runner user: not read ({uwords})")
    else:
        line("the runner user", [RUNNER_USER] if rc == 0 else [],
             "kept: whether this tool made it is not known, and you were asked above" if theirs == "begun" else  # R301
             "kept: this tool's record here does not name it as one this tool made" if theirs else
             "" if everything or not ours_left else f"kept for this tool's other runners here; {C0}uninstall --all{C1} takes "
             "it")
    mark = len(unread)
    home = f"/home/{RUNNER_USER}"
    folders = [x for x in (HOOKS_ROOT, RECORDS_ROOT, home) if there(x)]
    # R136 (the owner's fault 2): what an earlier uninstall left, as the person's record says it (read before this
    # run's own lines are added to it), still there and not met by this run: said again as it was said then
    foreign_now = rep.stayed.get("foreign") or {}
    # R222: from the latest section only, less what a setup has made since, and only what root tests as there in this
    # run (a place root does not read, as inside a gone user's home, which the home's own line names, and the public
    # places, is not said again from the list): said again, and carried into this run's section with its first time
    earlier = stayed_still_said(host, rep)
    carried = {f: earlier[f] for f in earlier
               if f not in foreign_now and stayed_shape(f) != "public" and root_test(host, f) is True}
    again = {f: (stayed_shape(f), what, stamp) for f, (stamp, what) in carried.items()}
    if again:
        rep.stayed["again"] = True  # what stayed is named below, so the leave's last line says so
    if theirs and home in folders:
        folders.remove(home)
        rep.ok(f"census: the folder {home}: kept: it is the home of the user {RUNNER_USER}, which this tool's "
               "record here does not name as one this tool made")
    if (rep.stayed.get("home") or ukind == "absent") and home in folders and home not in foreign_now \
            and home not in again:  # R167 (FAULT 2)
        folders.remove(home)  # named with why, every run; R136's own leave names it below with what it holds
        why = rep.stayed.get("home")  # change 2: the why and the step said where it stayed, never re-guessed here
        why = why if isinstance(why, str) else kept_home_why(host)
        if rep.stayed.get("home_left") or load_state(host).get("runner_home_left"):  # R136: with why, no command
            rep.ok(f"census: the folder {home}: kept: {why}")
        else:
            rep.ok(f"census: the folder {home}: stayed: {why}. It is yours. "
                   f"{kept_home_next(host, made=rep.stayed.get('home_made') if rep.stayed.get('home') else None)}")
    if rep.stayed.get("schedules") or rep.stayed.get("schedules_unread"):  # change 4: named with why, as warned
        rep.ok("census: " + schedules_stayed(rep.stayed.get("schedules") or [], rep.stayed.get("schedules_unread") or []))
    if rep.stayed.get("records") and RECORDS_ROOT in folders:  # R167: jobs' records only the runner user could read
        folders.remove(RECORDS_ROOT)
        rep.ok(f"census: the folder {RECORDS_ROOT}: stayed, with the jobs' records in "
               f"{', '.join(rep.stayed['records'])}: {rep.stayed.get('records_why') or 'they could not be read'}. "
               "They are yours to read or delete")
    foreign = foreign_now
    public = rep.stayed.get("public") or []
    every = dict(foreign, **({PUBLIC_KEY: ("public", [f"{p_} ({w})" for p_, w in public])} if public else {}))
    # R222: a leave that reaches its census ends the entries before it; where it named the kept home as made by this
    # tool and no longer here, its section says so, for a later run whose state uninstall --all has deleted
    why_home = rep.stayed.get("home")
    home_mark = (HOME_MADE_MARK if isinstance(why_home, str) and why_home.endswith("; this tool made that user and it "
                                                                                 "is no longer here") else "")
    listed = (record_left_behind(host, every, carried, home_mark) if every or carried or home_mark
              or host.read_checked(left_behind_path(host))[0] is not None else None)
    handed = rep.stayed.get("handed") or {}
    foreign = dict({f: (k, what) for f, (k, what, _) in again.items()}, **foreign)
    for path in sorted(foreign):  # R136 (the owner's word 2026-11-25): named with why, no command
        kind, what = foreign[path]
        if path in folders:
            folders.remove(path)
        theirs, kept = [], []  # what is not ours, and the folders of ours that stayed because they hold it
        for w in what:
            full = f"{path}/{w.split(' (')[0]}"
            inner = [k for k in foreign if k != path and (full == k or k.startswith(full + "/"))]
            if inner:
                name = f"{inner[0][len(path) + 1:]} (named on its own line)"
                if name not in kept:
                    kept.append(name)
            else:
                theirs.append(w)
        who = "the runner user did not make" if kind == "runner" else "this tool did not write"
        own = own_form_parts(path, theirs)  # R210: a part of this tool's naming form: what was read, never "not made"
        theirs = [w for w in theirs if w not in own]
        more = f" and {len(theirs) - LEFT_ON_SCREEN} more" if len(theirs) > LEFT_ON_SCREEN else ""
        holds = ([f"{', '.join(own)}, of this tool's naming form for a repository's folder, which its record here "
                  "does not name"] if own else []) + (
            [f"{', '.join(theirs[:LEFT_ON_SCREEN])}{more}, which {who}"] if theirs else []) + (
            [f"the folder{'s' if len(kept) > 1 else ''} {', '.join(kept)}, which stayed"] if kept else [])
        rep.ok(f"census: the folder {path}: kept: it holds {'; and '.join(holds)}; that stays, and the folders above it "
               "with it" + (f" (the whole list is in {listed})" if listed and more else "")
               + (f" ({handed[path]} of the runner user's there handed to root, as that user is deleted)"
                  if path in handed else "")
               + (f" (as the uninstall of {again[path][2]} found it: this tool's list in {left_behind_path(host)})"
                  if path in again else ""))
    for path in sorted(p_ for p_ in handed if p_ not in foreign):  # handed, in a folder that did not stay itself
        rep.ok(f"census: {handed[path]} of the runner user's in {path} handed to root, as that user is deleted")
    if rep.stayed.get("home_not_handed"):  # R136 (item 5): a hand that failed is named, never silent
        rep.warn(f"census: the folder {home}: {rep.stayed['home_not_handed']}; it stays of the number its user had")
    for src, f in rep.stayed.get("refused") or []:  # R136 (item 4): a name that failed its check, named
        rep.ok(f"census: {f!r}, named as a runner's folder in {src}: not the shape of a folder this tool makes "
               f"(directly in {RUNNERS_HOME}, no '..'), so it is not deleted, and nothing in it or by its name is")
    gave = rep.stayed.get("public_handed") or []
    unlisted = rep.stayed.get("public_unlisted") or []
    if public or gave:  # R136 (item 2; change 2): what stayed of the runner user's there, and root's walk's hand
        more = f" and {len(public) - LEFT_ON_SCREEN} more" if len(public) > LEFT_ON_SCREEN else ""
        rep.ok(f"census: in {PUBLIC_KEY}: "
               + ("kept: " + ", ".join(f"{p_} ({w})" for p_, w in public[:LEFT_ON_SCREEN]) + more + "; that stays"
                  + (f" (the whole list is in {listed})" if listed and more else "") + "; " if public else "")
               + (f"{plural(len(gave), 'thing')} of the runner user's number handed to root, as that user is deleted"
                  + (", " + ("it was" if len(gave) == 1 else f"{len(unlisted)} of them were") + " not in that user's "
                     f"own listing (it could not read where {'it sits' if len(unlisted) == 1 else 'they sit'})"
                     if unlisted else "")
                  if gave else "nothing of the runner user's number was left there to hand to root (root's walk, "
                  "read back)"))
    if rep.stayed.get("public_gone"):  # R136 (the owner's decision): a walk passed over on find's "not there" lines, said
        n = rep.stayed["public_gone"]
        rep.ok(f"census: in {PUBLIC_KEY}: {plural(n, 'thing')} of other programs went away while root's walk ran "
               f"(find said {'it was' if n == 1 else 'each was'} no longer there); the walk's list is taken as read")
    # R222: an earlier entry for the public places is not said again: root reads nothing in a place every user
    # writes, so no run can say from the list alone that it stays
    line("folders", folders, "" if everything else f"kept; {C0}uninstall --all{C1} takes them", mark)
    if isinstance(state_left, str):  # row R324: what was not read is said so, never "none" left
        rep.warn(f"census: this tool's state folder ({host.state_dir()}): not read ({state_left})")
    elif state_left is not None:
        foreign, aside = rep.stayed.get("state"), rep.stayed.get("aside")
        line("this tool's state folder", [host.state_dir()] if state_left else [],
             (f"kept: it holds {', '.join(foreign)}, which this tool did not write; that and the folder are yours"
              if foreign else f"kept: it holds {', '.join(aside)}, {ASIDE_WHY}" if aside else
              "kept: its journal could not be moved to your record (said above)") if state_left else "")
    if everything and packages is not None:  # R139 (rule 8): what was added while the dependency script ran stays
        names, unread = packages.get("dependency_packages") or [], packages.get("dependency_packages_unread")
        head = "census: system packages added while the runner's dependency script ran: "
        why = "installed for the whole system, and another program may use them now"
        at = begun_packages(packages)  # R301: begun and not known is never "none"
        if at:
            cut = f"a setup began that script at {at} and ended before what it added was read"
            rep.ok(f"{head}{', '.join(names) + '; ' + cut + ', so there may be more' if names else 'not known: ' + cut}"
                   f"{packages_log(host)} (kept, whatever they are: {why})")
        elif names and unread:  # an error is never an absence: both are said
            rep.ok(f"{head}{', '.join(names)}; at one setup the list could not be read, so there may be more (kept, "
                   f"whatever they are: {why})")
        elif names:
            rep.ok(f"{head}{', '.join(names)} (kept: {why})")
        elif unread or packages.get("dependency_packages") is None:  # not read, or a setup that did not record it
            rep.ok(f"{head}{'could not be read' if unread else 'not recorded'} at setup (kept, whatever they are: "
                   f"{why})")
        else:
            rep.ok(f"{head}none")
        if packages.get("dependency_packages_changed"):  # R186: beside the added ones, with both versions
            rep.ok("census: system packages whose version changed while the runner's dependency script ran: "
                   f"{versions_said(packages['dependency_packages_changed'])} (kept at those versions: {why})")
    if everything:  # G6.13 (R117, rule 8): the folder the skill was downloaded into is named, so nobody guesses at it
        skill_folder_census(host, skill_folder, rep)
    gh_login_census(host, rep)
    old_env_words(host, rep)
    # G6.10, INV6: last, the person's record, kept: theirs.
    n = host.record_count()
    if n is None:
        rep.warn(f"census: your record of what this tool did ({host.record_dir()}): not read")
    elif rep.stayed.get("record") and n != (0, 0):  # R136 (rule 8): the record's own files went; the person's stay
        rep.ok(f"census: your record folder: {host.record_dir()}, kept: it holds {', '.join(rep.stayed['record'])}, "
               "which this tool did not write; that and the folder are yours"
               + (f"; and {LIST_IS}" if LEFT_BEHIND in (host.record_names() or []) else ""))
    elif host.record_names() == [LEFT_BEHIND]:  # R310: a typed delete took the rest; the same command never takes it
        rep.ok(f"census: your record folder: {host.record_dir()}, kept: it holds {LIST_IS}")
    elif n != (0, 0):
        envs = kept_envs(host)  # R362: the person's own lines, said where the folder is named
        rep.ok(f"census: your record of what this tool did: {host.record_dir()}, {plural(n[1], 'line')} in "
               f"{plural(n[0], 'file')}, kept: it is yours. "
               + (f"It holds {', '.join(envs)}, with the lines of a runner's settings file, your own too, and such a line "
                  "can be a key or a password: read it before you share or back up that folder. " if envs else "")
               + f"Delete it whenever you like, or run {C0}uninstall --all "
               f"--delete-record{C1} in your own terminal")


def old_env_words(host: Host, rep: Report) -> None:
    """R369: a version before 0.1.7 journaled words of a kept settings file as variable names, and such a word can be a
    piece of a key. Each such line is named by its file and its number, no word of it said; the tool never edits it."""
    for path in (os.path.join(host.state_dir(), "journal.log"), os.path.join(host.record_dir(), "journal.log")):
        text, why = host.read_checked(path)
        if why:
            rep.warn(f"census: the journal {path}: not read ({as_read(why)}), so whether an earlier version of this tool "
                     "wrote words of a runner's settings file there is not known")
            continue
        at = [str(i) for i, x in enumerate((text or "").split("\n"), 1) if OLD_ENV_WORDS.match(x)]
        if at:
            rep.warn(f"census: the journal {path}, line{'s' if len(at) != 1 else ''} {', '.join(at)}: an earlier version "
                     "of this tool wrote words of a runner's settings file there as variable names, and such a word can "
                     "be a piece of a key. This tool does not change the line: read it before you share or back up that "
                     "file, and take it out if it holds such a piece")


def gh_login_census(host: Host, rep: Report) -> None:
    """R166 (G6.33): gh's own file holding a login for github.com as plain text (seen after the step R160 prints)
    outlives this tool, so the census says so in one line: it is gh's, this tool did not write it and does not remove
    it, and it stays. A file that could not be read is said so (an error is never an absence); no login there, no
    line. gh's own way to take it out is not named here until that step is seen in a proof (the row's own words)."""
    kind, _ = hosts_file_login(host)
    path = os.path.join(host.gh_env().get("GH_CONFIG_DIR") or gh_config_dir(host.environ(), host.home()), "hosts.yml")
    if kind == "yes":
        rep.ok(f"census: gh's login for github.com, kept as plain text in {path}: it is gh's; this tool did not write "
               "it and does not remove it, and it stays (your account and this computer's admins can read it)")
    elif kind == "unread":
        _, why = host.read_checked(path)
        rep.warn(f"census: gh's file {path}: not read ({as_read(why) if why else 'nothing read'}), so whether it holds "
                 "a login for github.com as plain text is not known; it is gh's, and this tool does not remove it")


def skill_folder_census(host: Host, src: dict | None, rep: Report) -> None:
    """G6.13 (R117; R161, rule 29 (e)): after `uninstall --all` the census names where the skill came from and whose
    it is: a plugin by its name and what Claude Code's own list says of it (never its version folder); a clone by its
    folder, still there or gone; or not known here. An agent fills a silence (run J: it offered to delete the clone,
    a step the tool never printed), so nothing of the skill's is left unnamed."""
    src = src or {}
    if src.get("plugin"):
        named = plugin_listed(host, src["list"], src["plugin"])
        if named is None:
            rep.warn(f"census: whether the skill {src['plugin']} is still installed in Claude Code: not read (its own "
                     f"list, {src['list']}, could not be read)")
        elif named:
            rep.ok(f"census: the skill {src['plugin']}: still installed in Claude Code (its own list names it); "
                   "Claude Code's own plugin uninstall takes it off that list and leaves its folder in Claude Code's cache; "
                   "this tool touches neither")
        else:
            rep.ok(f"census: the skill {src['plugin']}: Claude Code's own list names it nowhere, so it is not "
                   "installed there now")
        return
    root = src.get("clone")
    if not root:
        rep.warn("census: the folder this skill was downloaded into: not known on this computer (setup did not "
                 "write it down)")
        return
    there = host.there(root)
    if there is None:
        rep.warn(f"census: the folder this skill was downloaded into ({root}): not read")
    elif not there:
        rep.ok(f"census: the folder this skill was downloaded into ({root}): gone")
    else:
        rep.ok(f"census: the folder this skill was downloaded into: {root}, still there; it is yours to keep or "
               "delete, and this tool does not touch it")


def emptied_by(host: Host, data: dict, repo: str | None, everything: bool) -> list[str]:
    """R309: every folder this uninstall empties as the runner user."""
    runners = data.get("runners") or {}
    going = sorted(runners) if everything or not repo else [r for r in (repo,) if r in runners]
    folders = [f for f in (str((runners[r] or {}).get("folder") or "") for r in going) if f and runner_folder_shaped(f)]
    out = folders + [records_dir_of(f) for f in folders]
    if (everything or not set(runners) - set(going)) and user_made(host, data):
        out = [f"/home/{RUNNER_USER}"] + [f for f in out if not f.startswith(f"/home/{RUNNER_USER}/")]
    return out


def mounts_stop(host: Host, rep: Report, tops: list[str], public: bool = False) -> bool:
    """R309 (seen 2026-12-13, a stock Ubuntu 24.04.5): a disk or a folder that somebody mounted where uninstall empties.
    Three answers: none; some, each named with the step that takes it away; or not read. The last two stop. `public`:
    the places any user can write, where a mount stops it only when something of the runner user's is in it (asked as
    that user, so after the admin password)."""
    found, unread = [], []
    for top in tops:
        m, why = mounts_inside(host, top, itself=top != f"/home/{RUNNER_USER}")
        found += m
        unread += [why] if why else []
    for top in PUBLIC_TMP if public else ():
        m, why = mounts_inside(host, top)
        unread += [why] if why else []
        for x in m:
            rc, out = as_runner(host, ["find", x, "-xdev", "-user", RUNNER_USER, "-print0", "-quit"])
            if rc not in (0, 1):  # find ends 1 where it met a folder that user may not enter
                unread.append(f"{mounted_names([x])}: {code_words('find', rc, out, tail(out))}")
            elif nul_items(out):
                found.append(x)
    if unread:
        rep.stop("could not read whether a disk or a folder is mounted in what this command empties "
                 f"({'; '.join(sorted(set(unread)))}). It could delete what is in one, so it deletes nothing there. "
                 + settle_first())
    elif found:
        rep.stop(f"a disk or a folder is mounted in what this command empties: {mounted_names(found)}. It could delete what is "
                 "in it, so it deletes nothing there. Your next step: take it away first, which deletes nothing in it: "
                 f"{umount_step(found)}; then run the same command again")
    return bool(unread or found)


def user_left_to_finish(data: dict) -> bool:
    """R130 (the owner's item 7, 2026-11-25): the last runner here is gone and this tool's record still says it made the
    runner user: a last uninstall stopped before the user was deleted (its stop said "run the same command again"), so
    the same command finishes it. runner_user_made goes from the record only when the user is deleted (or its home is
    left, named), so this never takes a user this tool did not make."""
    return not (data.get("runners") or {}) and bool(data.get("runner_user_made"))


@where_set_up
@record_guard
def uninstall(repo: str | None, everything: bool = False, wait_s: int = DRAIN_WAIT_S, poll_s: float = 10,
           host: Host | None = None, gh: GitHub | None = None, out=None, interactive: bool | None = None,
           delete_record: bool = False) -> int:
    """G6: `uninstall <owner/repo>` takes one runner away on both sides; `uninstall --all` also takes the runner user, the
    watch, the slice, the tool's folders and `~/.minions/`, and opens a pull request that puts moved jobs back."""
    host = host or Host()
    gh = gh or GitHub(host)
    rep = Report(out)
    if repo and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        rep.stop(f"not a repository name: {repo!r} (write owner/name)")
        return rep.code()
    unread = names_unread(host)
    if unread:  # R136 (item 4): the third answer, before anything changes
        rep.stop(f"could not read {'; '.join(unread)}: this tool's record of what it made here, so nothing is deleted "
                 "on its word and nothing was changed. Your next step: settle what it says first (the file back as this "
                 "tool wrote it, or readable by you); then run the same command again")
        return rep.code()
    if host.system() == "Windows":  # G8.59
        if everything:
            return uninstall_all_on_windows(host, gh, rep, interactive, wait_s, poll_s, delete_record)
        return uninstall_on_windows(repo, host, gh, rep, interactive, wait_s, poll_s)
    settle_begun_user(host, rep)  # R301: before the record is read for what this tool made
    data = load_state(host)
    rep.user_made_at_start = bool(data.get("runner_user_made"))  # R222: read before --all deletes the state
    adopt_unfinished(host, data, None if everything or not repo else {repo})
    runners = data.get("runners") or {}
    if repo and repo not in runners and not everything and not user_left_to_finish(data):
        if lost_stop(host, rep, data):  # R210: "nothing to uninstall" is never said over what carries its names
            return rep.code()
        rep.ok(f"no runner of ours serves {repo} on this computer: nothing to uninstall")
        census(gh, host, [repo], False, rep)
        return rep.code()
    if everything:
        found = lost_setup(host, data)  # R210: before any change, the watch's removal included
        if found and found["live"] and (found["unread"] or any(lv for *_, lv in found["units"])):
            lost_all_stop(host, rep, found)
            return rep.code()
    # R309: before anything is asked or changed. With the runner's user gone, nothing is emptied as it (R173)
    if not runner_gone(host) and mounts_stop(host, rep, emptied_by(host, data, repo, everything)):
        return rep.code()
    if interactive is None:
        interactive = host.isatty()
    target = "--all" if everything else (repo or "")
    rec = " --delete-record" if delete_record else ""
    if not persons_own_eyes(host, rep, uninstall_lines(host, repo, everything, data), interactive,
                            f"{C0}python3 -I {shell_word(tool_path())} uninstall {target}{rec}{C1}"):
        return rep.code()
    if not ask_admin_once(host, rep, interactive, "uninstall"):
        return rep.code()
    last = everything or not set(runners) - {repo}
    if last and user_made(host, data) and runner_user_state(host)[0] == "there" and mounts_stop(host, rep, [], public=True):
        return rep.code()
    repos = ([repo] if repo in runners else []) if repo and not everything else sorted(runners)  # item 7: [] finishes
    known = sorted(set(repos) | set(data.get("moves") or {}) | ({repo} if repo else set()))
    next_cmd = "uninstall --all" if everything else f"uninstall {repo}"
    stays = begun_download_away(host)  # R300
    if stays:
        rep.stop(stays)
        return rep.code()
    if everything and not watch_off(host, rep):
        return rep.code()
    if everything:
        take_holds_away(host, rep)  # R295: the watch is read stopped, so nothing writes one again
    for rp in repos:
        if not remove_one(gh, host, rp, data, rep, wait_s, poll_s, next_cmd):
            return rep.code()
    if not everything and not (load_state(host).get("runners") or {}):
        # R130 (rule 28): the last runner is gone, so its user goes too: nothing a job of this repository left behind
        # (a crontab, an at job, a process, a file in /tmp) is there for the next repository set up here.
        if not remove_runner_user(host, rep):
            return rep.code()
    if everything:
        if not remove_shared(host, rep):
            return rep.code()
        # R313: each repository is asked, then this tool's record and its copy go only if no line is left on them alone.
        owed = [rp for rp in sorted(data.get("moves") or {}) if not put_back(gh, host, rp, data, rep)]
        if owed:
            rep.stop(f"the jobs of {', '.join(owed)} that move brought to this computer are not put back, and they wait for a runner that is "
                     "gone. So this tool's record and its own copy stay: its record alone names each line as it was before move. Your next "
                     "step: settle what the line above says, or put those lines back by hand on GitHub; then run the same command again. "
                     "The lines: " + "; ".join(lines_before_move(data["moves"][rp]) for rp in owed))
            return rep.code()
        updates_back(host, data, rep)  # R368: while the record of what was there still stands
        journal_copy_removal(host)  # it asks as root, so a late step before it stops here and the record stays (R300)
        journal(host, "delete", f"{host.state_dir()} (the last step but the tool's copy)")
        if keep_journal_record(host, rep):  # G6.10: the journal is the person's record; not kept, not deleted
            aside = aside_files(host)  # R205: what restore set aside is kept, never deleted, and named as such
            left = [n for n in delete_ours(host.state_dir(), STATE_NAMES) if n not in (aside or [])]  # R129 (rule 23)
            say_aside(host, rep, aside)
            if left:
                rep.ok(f"this tool's files in {host.state_dir()} are deleted; left there, not written by this tool: "
                       f"{', '.join(left)}")
                rep.stayed["state"] = left  # R136 (rule 8): the person's, named in the census with why
        if delete_record:
            delete_record_if_typed(host, rep)
        remove_copy(host, rep, kept_skill_from(data))  # R167 (answer 6): the copy the person runs uninstall from goes last
        # Rule 8: the census is the last thing printed; it names this tool's state folder and the person's record.
        there, unread = there_or_why(host.state_dir(), follow=True)
        census(gh, host, known, True, rep, state_left=unread if there is None else os.path.isdir(host.state_dir()),
               skill_folder=kept_skill_from(data), packages={k: data.get(k) for k in (
                   "dependency_packages", "dependency_packages_unread", "dependency_packages_changed", "begun")})
        left = None if rep.stopped else lost_setup(host, load_state(host))  # R210: read again at the very end
        if left and left["live"]:  # R210: never "off this computer" while what carries its names can still run
            rep.warn(left_words(left))
            rep.not_off = True
        elif (left or set(rep.stayed) - HANDED_ONLY) and not rep.stopped:  # R136: the leave went to its end
            rep.ok(off_words(left, bool(rep.stayed.get("aside"))))
        return rep.code()
    if delete_record:
        delete_record_if_typed(host, rep)
    say_aside(host, rep, aside_files(host))
    census(gh, host, known, False, rep)
    return rep.code()


ASIDE_WHY = ("set aside by restore: a record of this tool's that could not be read, kept beside the record under a "
             "dated name and never deleted by this tool; it is yours to read or delete")


def aside_files(host: Host) -> list[str] | None:
    """R205: what restore set aside in the state folder, by its exact name format; None when the folder could not be
    read (row R324: never "none set aside" for what was not read)."""
    try:
        return sorted(n for n in os.listdir(host.state_dir()) if RECORD_ASIDE.fullmatch(n))
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError:
        return None


def say_aside(host: Host, rep: Report, aside: list[str] | None) -> None:
    if aside is None:
        rep.warn(f"what restore may have set aside in {host.state_dir()} could not be read, so none of it is named "
                 "here; this tool never deletes it")
    elif aside:
        rep.ok(f"kept in {host.state_dir()}: {', '.join(aside)}: {ASIDE_WHY}")
        rep.stayed["aside"] = aside


@record_guard
def look(repo: str, start: bool, host: Host | None = None, gh: GitHub | None = None, out=None,
         show_names: bool = False, delete_start_runs: bool = False) -> int:
    host = host or Host()
    gh = gh or GitHub(host)
    rep = Report(out)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        rep.stop(f"not a repository name: {repo!r} (write owner/name)")
        return rep.code()
    found: dict = {}
    _WROTE["look"] = state_path(host)  # R274: a stop below says the mark record_look writes as this look ends
    try:
        return _look(repo, start, host, gh, rep, found, show_names, delete_start_runs)
    finally:
        _WROTE["look"] = ""
        try:
            record_look(host, repo, rep, found.get("survey"))
        except OSError as e:
            rep.warn(f"could not write this look down in {host.state_dir()}: {e}; setup will ask for a new look")


def _look(repo: str, start: bool, host: Host, gh: GitHub, rep: Report, found: dict, show_names: bool = False,
          delete_start_runs: bool = False) -> int:
    if not check_github_cli(host, rep, repo):
        return rep.code()
    if not check_admin(host, rep):
        return rep.code()
    data = check_repository(gh, host, repo, rep)
    if data is None:
        return rep.code()
    answer, words = moved_home(host)
    if answer:  # R398
        rep.warn(words + (", so setup stops here" if answer == "another" else ""))
    unread = home_unread(host)
    if unread:  # R399
        rep.warn(f"{unread}, so setup stops here")
    late_start_runs(gh, host, repo, rep, delete_start_runs)  # R257: before a new test, so its own run is not mixed in
    if start:
        start_test(gh, host, repo, rep)
    elif lacks_workflow(host):
        # R246: the start test pushes a workflow file; without the permission its yes could only meet a refusal.
        # The permission's own need-you line (above) says it is the person's step; the yes comes after it.
        rep.ok("start test: asked for once your login has GitHub's workflow permission (the test is one workflow "
               "file)")
        recent_runs(gh, repo, rep)
    else:
        rep.need("say yes to one start test: it pushes a temporary branch with one workflow file, its job runs on "
                 "no machine; the branch is deleted when the test ends, and its run too once GitHub has made it (a "
                 "run GitHub makes later can stay, waiting for a machine that never comes, until GitHub ends it on its "
                 "own); then run "
                 f"{C0}look {repo} --start-test{C1}", blocks=False)
        recent_runs(gh, repo, rep)
    if rep.stopped:
        return rep.code()
    check_secrets(gh, repo, (data.get("owner") or {}).get("type"), rep)
    s = survey(host, rep, repo)
    found["survey"] = s
    windows = s.get("system") == "Windows"
    lim = slice_limits(s)
    floor = memory_floor_line(repo, lim)
    (rep.warn if floor or windows else rep.ok)(WIN_NO_LIMIT if windows else floor or limits_in_words(lim, repo))
    lives = what_lives_here(host, rep, show_names, repo)
    s["serves"], s["serves_what"] = lives["serves"], lives["serves_what"]  # R72: setup reads it
    check_workflows(gh, repo, s, rep)
    cost = check_cost_rule(host, rep)  # its own line first: a line of another kind would end the block
    before_setup_words(repo, s, lim, floor, rep)
    rep.tell(cost)
    return rep.code()


LONG_SLEEP_MIN = 10  # G7.9: GitHub failed a job about 10 minutes after the computer fell asleep (seen 2026-11-22)
def laptop_words(repo: str | None) -> str:
    return ("a laptop takes jobs only while it is awake, on the network and (by default) on mains power; "
            f"{C0}resume {repo_word(repo)} --on-battery-too{C1} lets it take jobs on battery as well{placed(repo)}")


MEMORY_TRADE_OFF = ("A job that needs more memory than this computer's limit for jobs fails when it reaches it, and "
                    "status names it, instead of running slowly; jobs are kept out of this computer's swap where it "
                    "holds that.")
JOB_TOOLS = ("A job here has only the tools installed on this computer: a job that stops with \"command not found\" "
             "needs that tool installed here.")  # G7.12: what GitHub's computers carry is only good to know (README)


def before_move_words(s: dict, rep: Report) -> None:
    """G7.14 (R111): what the person must hear before their merge moves jobs here, printed by `move` as its own
    numbered block just before it asks for that merge (the owner's ruling, 2026-11-23: each line at the moment it
    matters; nine lines before setup were more than the smallest model carried whole)."""
    if s.get("system") == "Windows":  # G8.62: what is true there: the watch needs the person signed in, and nothing holds off sleep
        rep.tell("While this computer is off, asleep or held, your checks wait, and GitHub cancels a check that has "
                 f"waited {GITHUB_GIVES_UP_H} hours.")
        rep.tell(f"The watch here reads whether the repository is still private while you are signed in. {WIN_NOT_SIGNED_IN}")
        rep.tell("A restart of this computer cancels the job running on it, and a job is lost when this computer goes to sleep: this "
                 "version does not hold off sleep while a job runs.")
        rep.tell(JOB_TOOLS)
        return
    rep.tell("While this computer is off, asleep or held, your checks wait, and GitHub cancels a check that has "
             f"waited {GITHUB_GIVES_UP_H} hours.")
    rep.tell("A restart of this computer cancels the job running on it, a short sleep only delays it, and a sleep of "
             f"more than about {LONG_SLEEP_MIN} minutes fails it on GitHub, which status names as cut, not as your "
             "test failing; while a job runs, this computer does not fall asleep by itself, but a sleep you ask for, "
             f"the lid or a low battery still puts it to sleep, {sleep_delay_words(s.get('sleep_delay'))}.")
    rep.tell(JOB_TOOLS)


def before_setup_words(repo: str, s: dict, lim: dict, floor: str | None, rep: Report,
                       limits_words: str | None = None) -> None:
    """G7.10 (P1a run B): what the person must hear before setup, printed by the tool for the agent to pass on word
    for word. A list in the skill file was skipped by a small model; a line the tool prints is not. Only what matters
    before setup (G7.14): the rest is said where it matters."""
    windows = s.get("system") == "Windows"
    rep.tell(f"Anyone who can push to {repo} can run code on this computer, " + (
        "in an account of the runner's own, which is not an administrator." if windows else
        f"as its own user {RUNNER_USER}, which has no admin rights."))
    rep.tell(f"This is for a private repository only: the tool refuses a public one, and if {repo} is made public "
             "later its runner stops taking jobs, because on a public one a stranger's pull request could run code on "
             "this computer.")
    rep.tell(WIN_NO_LIMIT if windows else floor or limits_words or limits_in_words(lim, repo))  # R217: setup passes its own, with no command
    # G7.14 (R111): waiting checks, restarts and sleep, and a job's tools are said by `move`, before the merge that
    # moves jobs here; the memory cap's trade-off by `status`, where it names a job the cap stopped.
    if windows and (s.get("battery") or s.get("lid")):
        rep.tell("This computer is a laptop: " + WIN_LAPTOP + ".")
    elif s.get("battery"):
        rep.tell("This computer has a battery: " + laptop_words(repo) + ".")
    elif s.get("lid"):
        rep.tell("This computer has a lid: " + laptop_words(repo) + ".")
    rep.tell("This version serves one repository per computer.")  # G7.12: no promise about a later version



class _Lines(list):
    """The lines of a block, collected by the same functions that tell them (one wording, G7.15)."""

    def tell(self, text: str) -> None:
        self.append(text)


ADMIN_MAKES = (f"With your admin password, setup makes the user {RUNNER_USER}, GitHub's runner as a service that starts "
               "at boot, a slice that holds the limits, job hooks and the watch (a timer that runs this tool's own copy "
               "every 5 minutes), runs the dependency script that comes with that runner, which may install system "
               "packages and is told to ask nothing, so that each package takes its own default answer, and it writes "
               "each step first in a journal that is kept for you as your record.")
MEMORY_BEFORE_SETUP = ("A job that needs more memory than this computer's limit for jobs is stopped when it reaches it, "
                       "and status names it; where this computer cannot keep jobs out of its swap, such a job may run "
                       "slowly instead, and setup says so.")  # true either way: whether swap is held is read only later
LEAVING_KEEPS = (f"{C0}uninstall --all{C1} takes all of it off this computer again and keeps your record of what it did; "
                 "deleting that record is only ever your own choice, typed by you.")


def setup_lines(repo: str, s: dict, lim: dict) -> list[str]:
    """G7.15 (R112): what the person must hear before setup changes anything, read on their own screen: look's block,
    the memory cap's trade-off, move's block, what admin rights make, what leaving takes and keeps, the cost pointer."""
    first, then = _Lines(), _Lines()
    before_setup_words(repo, s, lim, None, first, setup_limits_words(lim, repo))  # R217
    before_move_words(s, then)
    one = first.pop()  # "This version serves one repository per computer."
    return [*first[:3], MEMORY_BEFORE_SETUP, *first[3:], *then, one, ADMIN_MAKES, LEAVING_KEEPS, COST_POINTER]


def uninstall_lines(host: Host, repo: str | None, everything: bool, data: dict) -> list[str]:
    """G7.15 (R112): what the person must hear before uninstall changes anything: what it takes off, that their record
    is kept, and the pull request that puts moved jobs back (theirs to merge; its own checks start when it opens)."""
    record = os.path.join(host.home(), RECORD_NAME)
    moves = data.get("moves") or {}
    found = lost_setup(host, data) if everything else None  # R210: read before it is said, as at the end
    if found:
        left = "; ".join(([f"the user {RUNNER_USER}"] if found["user"] else [])
                         + [f"the runner service {u}" for u, *_ in found["units"]])
        lines = ["This takes off this computer every runner of this tool that its record here names, the watch, the "
                 "slice and this tool's copy, holding new jobs first so that none starts here while it works. It leaves "
                 f"as it is what carries this tool's own names and no record of this tool here names ({left}): that "
                 "stays, and this run's last line names it."]
    elif everything:
        lines = ["This takes off this computer every runner of this tool, the watch, the slice, the user "
                 f"{RUNNER_USER} and this tool's copy, holding new jobs first so that none starts here while it works."]
    elif repo not in (data.get("runners") or {}):  # R130 (item 7): a last uninstall that stopped before its user went
        lines = [f"The runner for {repo} is already off this computer; this takes the user {RUNNER_USER} off it too, with "
                 "everything its jobs left running or scheduled, which the last uninstall here stopped before; the watch "
                 f"and the slice stay until {C0}uninstall --all{C1}."]
    elif set(data.get("runners") or {}) <= {repo}:  # R130: the last runner here; its user goes with it
        lines = [f"This takes the runner for {repo} off this computer, holding new jobs first so that none starts here "
                 f"while it works, then the user {RUNNER_USER} with everything its jobs left running or scheduled; "
                 f"the watch and the slice stay until {C0}uninstall --all{C1}."]
    else:
        lines = [f"This takes the runner for {repo} off this computer, holding new jobs first so that none starts here "
                 f"while it works, and leaves the watch, the slice and the user until {C0}uninstall --all{C1}."]
    lines.append(f"Your record of what this tool did is kept in {record}; deleting it is only ever your own choice.")
    return lines + moved_jobs_lines(repo, everything, moves)


def moved_jobs_lines(repo: str | None, everything: bool, moves: dict) -> list[str]:
    """G7.15: what uninstall does with the jobs that `move` brought here, on either kind of computer."""
    if everything and moves:
        return ["Then it opens a pull request that puts each moved job back where it ran before, which you merge "
                "and which starts its own checks when it opens, as any pull request does; until you merge it, "
                "those jobs wait for a runner."]
    if not everything and repo in moves:
        return [f"The jobs of {repo} moved here still ask for this tool's runner, so they wait for one until a "
                f"pull request puts them back; {C0}uninstall --all{C1} opens it."]
    return []


def persons_own_eyes(host: Host, rep: Report, lines: list[str], interactive: bool, command: str) -> bool:
    """G7.15 (R112, rule 7): the person's own terminal shows what they must hear before anything changes, and the
    command goes on only when they press Enter there. Where nobody can press a key (an agent's shell), nothing is
    changed and the command for the person is printed. `command` is the backticked line, as printed."""
    if not interactive:
        rep.need(f"this step is yours, in your own terminal: run {command} there. Before it changes anything it shows "
                 "you what you must read, and it goes on only when you press Enter")
        return False
    rep.here = True
    for text in lines:
        rep.tell(text)
    rep.need("read the lines above, then press Enter here to go on; Ctrl-C stops it, and nothing has been changed yet"
             + record_only(),
             blocks=False, answered_here=True)
    rep.here = False
    if not outside_hold(("enter", command, tuple(lines)), host.read_enter, none_read=lambda got: not got):
        rep.stop(f"no Enter was read: nothing was changed{record_only()}. Run the same command again in your own "
                 "terminal")
        return False
    rep.ok("you read the lines and pressed Enter")
    return True


def tool_path() -> str:
    """The path of this running copy of the tool, for a command the person types (G7.15), as it was given: read from
    no disk (row R324), so a folder on the way that Windows will not follow never stops the line before it is said."""
    return os.path.abspath(__file__)


def tool_cmd() -> str:
    """R167 (2026-11-24): the command that runs this copy, its path quoted for the shell, so a
    folder with a space in its name is one argument when the line is typed or pasted as printed."""
    return f"python3 -I {shell_word(tool_path())}"

class Parser(argparse.ArgumentParser):
    """G8.3: a command typed wrong exits 64, never 2 (2 is `stop`)."""

    def _print_message(self, message, file=None):
        """G8.13, G8.36: argparse's own lines too may meet a reader that stopped; before Python 3.12 that was a traceback."""
        file = file or sys.stderr
        try:
            file.write(message or "")
        except OSError as e:
            if not reader_stopped(e):
                raise
            quiet_stream(file)

    def error(self, message: str):
        self.print_usage(sys.stderr)
        say_lines(f"{self.prog}: the command was typed wrong: {message}", sys.stderr)
        raise SystemExit(EXIT_USAGE)


def repo_arg(text: str) -> str:
    """Rule 31 (iv): a repository's name is GitHub's own form, owner/name of letters, digits, '.', '-' and '_', on
    every command, so a name typed in is never a value that a printed command line could not carry as it stands."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", text):
        raise argparse.ArgumentTypeError("a repository is owner/name, in letters, digits, '.', '-' and '_' only")
    return text


def parser() -> Parser:
    ap = Parser(prog="minions.py", description="Windstorm Repo Minions " + VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=Parser)
    lk = sub.add_parser("look", help="read the repository and this computer; change nothing")
    lk.add_argument("repo", type=repo_arg, help="owner/name of a private GitHub repository")
    lk.add_argument("--start-test", action="store_true",
                    help="with your yes: one job on a temporary branch, run on no machine, then deleted")
    lk.add_argument("--delete-start-test-runs", dest="delete_start_runs", action="store_true",
                    help="with your yes: delete the runs an earlier start test left on the repository")
    lk.add_argument("--show-names", action="store_true",
                    help="name the containers and other runner services found here (their names may be your projects')")
    st = sub.add_parser("setup", help="install one runner for one private repository on this computer (Linux or Windows)")
    st.add_argument("repo", type=repo_arg, help="owner/name; needs a look of it on this computer under an hour old")
    st.add_argument("--limits", type=parse_limits, metavar="PROCESSORS,PERCENT",
                    help="what jobs here may use (default: half the processors and 60 %% of the memory)")
    st.add_argument("--beside-live-too", dest="beside_live", action="store_true",
                    help="your word to run jobs on a computer that serves something live")
    st.add_argument("--updates-on", dest="updates", action="store_true",
                    help="your word that Claude Code may update this skill, and all else from its catalog, by itself")
    mv = sub.add_parser("move", help="open a pull request that moves the jobs this computer can take; never merges")
    mv.add_argument("repo", type=repo_arg, help="owner/name; needs a fresh look and a runner of ours online")
    mv.add_argument("--verify", action="store_true", help="after your merge: see one real run finish here")
    mv.add_argument("--include-job", action="append", default=[], metavar="FILE:JOB",
                    help="your word to move one job that publishes or deploys")
    sa = sub.add_parser("status", help="both sides of each runner, the queue, the watch, and jobs a cut or limit stopped")
    sa.add_argument("repo", nargs="?", type=repo_arg, help="owner/name (default: every runner of ours here)")
    sa.add_argument("--wait-warn-minutes", type=int, default=WAIT_WARN_S // 60,
                    help="warn first about a job waiting longer than this behind our hold")
    sa.add_argument("--rerun", type=int, metavar="JOB_ID", help="your word: run one job a cut or our limit stopped again, once")
    sub.add_parser("watch", help="one pass of the watch (its timer runs it every 5 minutes)")
    sub.add_parser("session", help="one line when something is stopped, held, not read or behind (the plugin's hook "
                   "runs it as a Claude Code session starts)")
    rs = sub.add_parser("resume", help="lift a hold so jobs land on this computer again")
    rs.add_argument("repo", type=repo_arg, help="owner/name")
    rs.add_argument("--private-again", action="store_true",
                    help="your word that a repository that was not private is private again")
    rs.add_argument("--on-battery-too", dest="on_battery", action="store_const", const="too",
                    help="a laptop takes jobs on battery too (by default it is held on battery)")
    rs.add_argument("--on-battery-held", dest="on_battery", action="store_const", const="held",
                    help="back to the default: held on battery")
    dr = sub.add_parser("drain", help="hold the runner and wait until no job runs here; nothing is cut")
    dr.add_argument("repo", nargs="?", type=repo_arg, help="owner/name (with --restart: default every runner here)")
    dr.add_argument("--restart", action="store_true", help="before a planned restart: hold every runner here, wait")
    dr.add_argument("--stop", action="store_true", help="then stop the runner's service (only after the drain)")
    dr.add_argument("--wait-minutes", type=int, default=DRAIN_WAIT_S // 60, help="how long to wait for a job to end")
    dc = sub.add_parser("doctor", help="read back every promise of the install here; finish or undo a half-done step")
    dc.add_argument("repo", nargs="?", type=repo_arg, help="owner/name (default: every runner here)")
    sub.add_parser("restore", help="put the second copy of this tool's record in the place of a record that could "
                   "not be read; that file is kept beside it, never deleted")
    rm = sub.add_parser("uninstall", help="take a runner away on both sides; --all leaves nothing of this tool here")
    rm.add_argument("repo", nargs="?", type=repo_arg, help="owner/name (with --all: default every runner here)")
    rm.add_argument("--all", dest="everything", action="store_true",
                    help="also the runner user, the watch, the slice, the tool's folders and ~/.minions, and a pull "
                         "request that puts moved jobs back")
    rm.add_argument("--delete-record", action="store_true",
                    help="also delete your record of what this tool did; asks you to type delete at your terminal")
    rm.add_argument("--wait-minutes", type=int, default=DRAIN_WAIT_S // 60, help="how long to wait for a job to end")
    for p in (sa, rs, dr, dc, rm):  # HOME_VERBS
        p.add_argument("--home", metavar=HOME_PLACEHOLDER, help="read this tool's record in this home folder, where setup ran with another "
                       "home folder than a terminal you open has")
    return ap


PYTHON_FLOOR = (3, 10)
WINDOWS_PLANNED = "0.2.0"  # R239: the version the plan names for Windows; the tests and the workflow are held to it


def windows_floor_line(v: tuple) -> str:
    """G8.59: python_floor_line on Windows, where no system Python is and a person adds one."""
    return (f"stop this tool needs Python {PYTHON_FLOOR[0]}.{PYTHON_FLOOR[1]} or newer, and the one that runs it here is "
            f"{v[0]}.{v[1]}.{v[2]}; nothing was changed. Your next step: install a newer Python from python.org, then run the same "
            "command again")


def python_floor_line(v: tuple) -> str:
    return (f"stop this tool needs Python {PYTHON_FLOOR[0]}.{PYTHON_FLOOR[1]} or newer, and this computer's python3 is "
            f"{v[0]}.{v[1]}.{v[2]}; nothing was changed. This version runs where the system's own Python is new enough "
            "(Ubuntu 22.04 or newer, Debian 12 or newer): use such a computer for its jobs")


def umask_floor() -> int:
    """R134 (rule 28, NOTHING A SKILL MAKES IS WRITABLE BY ANOTHER ACCOUNT): whatever umask the tool was started with
    (a launcher can start it with 000), 022 is added before anything is made, so no file or folder of this tool, and
    nothing root makes for it (sudo starts from this umask too), is writable by another account. Returns the umask now."""
    given = os.umask(0o022)
    os.umask(given | 0o022)
    return given | 0o022


def stdin_forgiving() -> None:
    """R242: standard input is read with errors="replace" on every system: a byte that is not of its code page (a
    key in another code page, a paste) becomes a replacement mark, never an error, so Enter after it is still Enter.
    Nothing to do where there is no standard input, or where it cannot be changed."""
    change = getattr(sys.stdin, "reconfigure", None)
    if change is None:
        return
    try:
        change(errors="replace")
    except (OSError, ValueError):  # closed, or a stream that keeps its own errors
        pass


def streams_utf8() -> None:
    """R258: on Windows, standard output and standard error write UTF-8, a character that cannot be written replaced,
    never raised: a pipe or a file there takes the code page (cp1252 on GitHub's Windows runner), where a name in
    another script ends the command in Python's own encoding error. It runs before the Windows stop (R239) and the
    Python version check (R95), so the floor's own words pass through it: getattr and a try, the grammar of the
    oldest Python the floor check reads. A stream with no way to be changed so (one a caller replaced) is left as it
    is, and nothing raises. Elsewhere the encoding is never changed; R354: one that would raise on a character it
    cannot write (a name on GitHub, on a terminal that is not UTF-8) writes a question mark for it."""
    windows = sys.platform == "win32"  # R318: never Python's platform module, which on Windows starts cmd.exe
    for stream in (sys.stdout, sys.stderr):
        change = getattr(stream, "reconfigure", None)
        if change is None:
            continue
        try:
            if windows:
                change(encoding="utf-8", errors="replace")
            elif getattr(stream, "errors", None) == "strict":
                change(errors="replace")
        except Exception:  # R258: whatever a stream that is not Python's own raises, it is left as it is
            pass


# ------------------------------------------------------------------- one voice at the start of a session (R291, R292)
# hooks/hooks.json runs this when a Claude Code session starts, and gives it 10 seconds. Claude Code throws away the
# words of a hook that runs longer, which would be a silence, so the tool's own ends come before that one.
# Two starts of Python and the reading of this file come before the tool's own time begins: they have what is left (R389).
# No read begins after the first number, and one takes the second at most: the last ends by their sum.
SESSION_READS_S, SESSION_ONE_READ_S, SESSION_ALL_S = 4, 2, 6
SESSION_KEPT = 500  # sessions whose last line is kept, the newest ones (R372): one home can hold a hundred open ones
SESSION_LOCK_S = 1  # the longest wait for another session that writes there at the same moment
SAY = "Your next step: say \"{}\" here"


def since_words(now: dt.datetime, text: str | None) -> str:
    t = parse_stamp(text)
    return f"since {stamp(t)}, {minutes((now - t).total_seconds())} ago" if t else "since a time that was not written"


def on_windows(data: dict) -> bool:
    return any(m.get("windows") for m in (data.get("runners") or {}).values())


def step_of(windows: bool, command: str) -> str:
    """G8.56: the session line's one step. On Windows setup puts the copy and the hooks in place anew and nothing else (R319), and it
    needs an administrator's terminal, so it is status, whose own lines name the step."""
    return SAY.format("minions status" if windows else command)


def session_watch(host: Host, data: dict, now: dt.datetime) -> list[tuple[int, str]]:
    """The watch: its timer read now, and its heartbeat. One finding at most, the worst."""
    runs, boot, words, boot_w = watch_timer_now(host)
    last = (data.get("watch") or {}).get("time")
    every = int((data.get("watch") or {}).get("every_s") or WATCH_EVERY_S)
    # true at whatever moment it is read: the hook lets jobs run until the last read is that old
    refuses = (f"Once the watch's last read of a repository is {SEEN_PASSES * every // 60} minutes old, "
               f"the job hook here refuses its jobs {HOOK_CAVEAT} until the watch runs again")
    if runs == "no":
        return [(0, f"the watch is stopped (its last pass: {last or 'none yet'}). {refuses}. "
                 + step_of(host.system() == "Windows", "minions setup"))]
    if runs == "unread":
        return [(2, f"could not read whether the watch runs ({words}). " + SAY.format("minions status"))]
    ok_, beat = heartbeat_here(host, data, now)
    if not ok_ and not first_pass_to_come(host, data, now):
        return [(0, f"{beat}, though its timer runs. {refuses}. " + SAY.format("minions status"))]
    if boot == "no":
        return [(1, f"the watch does not start again when this computer restarts ({boot_w}). " + step_of(host.system() == "Windows", "minions setup"))]
    if boot == "unread":
        return [(2, f"could not read whether the watch starts when this computer restarts ({words}). "
                 + SAY.format("minions status"))]
    return []


def runner_finding(host: Host, data: dict, repo: str, mine: dict, now: dt.datetime) -> tuple[str, int, str] | None:
    """One runner: the first of these that is so, as (kind, rank, words), or None. What GitHub showed is said from the
    watch's own record of it. The line at a session's start and the hold files (R295) both read it here, so the two
    never say different things. A kind of HOLD_SAYS waits for the person; "unread" is one that was not read."""
    status_ = SAY.format("minions status")
    w = data.get("watch") or {}
    every = int(w.get("every_s") or WATCH_EVERY_S)
    if mine.get("public_stop"):
        return ("public", 0, f"{repo} was read public {since_words(now, mine['public_stop'].get('time'))}, so its runner here is "
                 f"stopped. {status_}")
    if mine.get("gone_on_github"):
        return ("gone", 0, f"GitHub no longer lists this computer's runner for {repo}, {since_words(now, mine['gone_on_github'])}. "
                 + step_of(host.system() == "Windows", f"minions setup {repo}"))
    if mine.get("hold_unread"):  # R379: asked, and GitHub's answer not read: neither held nor free, so no hold file says held
        return ("unread", 1, f"jobs of {repo} may be held here for {mine.get('held_for') or 'a hold'} "
                f"{since_words(now, mine.get('held_at'))}: GitHub's answer could not be read. " + SAY.format("minions status"))
    if mine.get("held_for"):
        return ("held", 1, f"jobs of {repo} are held here for {mine['held_for']} {since_words(now, mine.get('held_at'))}. "
                 + SAY.format("minions status"))
    if mine.get("windows"):  # G8.56
        kind, got = service_read(host, mine["unit"])
        rc, out, word = 0, got.get("why") or "", {"running": "active", "unread": ""}.get(kind, "failed")
        read = "it is not there" if kind == "gone" else f"Windows reads it {(got.get('State') or '').lower()}"
    else:
        rc, out = host.run(systemctl("is-active", mine.get("unit") or ""))
        word = (words_of(out) or [""])[0]
        read = f"systemd reads it {word}"
    if word in ("inactive", "failed"):
        return ("stopped", 0, f"the runner for {repo} is stopped on this computer ({read}), so its jobs wait. "
                 + step_of(host.system() == "Windows", f"minions setup {repo}"))
    if word not in RUNNING_STATES:
        return ("unread", 2, f"could not read whether the runner for {repo} runs ({out if mine.get('windows') else first_words(rc, out)}). {status_}")
    blind = (w.get("blind") or {}).get(repo)
    if blind and blind.get("passes", 0) >= SEEN_PASSES:
        return ("blind", 0, f"the watch could not read {repo} on GitHub {since_words(now, blind.get('since'))}, so the job "
                 f"hook here refuses its jobs {HOOK_CAVEAT}. {status_}")
    off = parse_stamp(mine.get("offline_since"))
    if off and (now - off).total_seconds() > 2 * every:
        return ("offline", 0, f"GitHub showed the runner for {repo} offline at each pass of the watch "
                 f"{since_words(now, mine['offline_since'])}, so its jobs wait. {status_}")
    if (mine.get("memory_held") or {}).get("passes", 0) >= HELD_PASSES:
        return ("memory", 1, f"a job of {repo} is held at this computer's memory limit. {status_}")
    starts = (w.get("starts") or {}).get(repo) or {}  # R361: what the watch last read of it, in three answers
    if starts.get("answer") == "stop":
        return ("unstarted", 0, (f"GitHub Actions is turned off for {repo}" if starts.get("off") else
                f"GitHub did not start the last finished run of {repo}") + f", read so {since_words(now, starts.get('since'))}. "
                + SAY.format(f"minions look {repo}"))
    if starts.get("answer") == "unread" and starts.get("reads", 0) >= SEEN_PASSES:
        return ("unread", 2, f"could not read whether GitHub starts the jobs of {repo} {since_words(now, starts.get('since'))}. "
                + status_)
    return None


def session_runner(host: Host, data: dict, repo: str, mine: dict, now: dt.datetime) -> list[tuple[int, str]]:
    return [x[1:] for x in [runner_finding(host, data, repo, mine, now)] if x]


def session_set_up(data: dict, now: dt.datetime) -> list[tuple[int, str]]:
    """R294: what the watch's last pass found of the units and the limits."""
    s = (data.get("watch") or {}).get("set_up") or {}
    step = step_of(on_windows(data), "minions doctor")
    return ([(1, f"{x} {'are not as setup wrote them' if x.startswith('the limits') else 'is not as setup wrote it'}, "
                 f"{since_words(now, s.get('since'))}. {step}") for x in s.get("differ") or []]
            + [(2, f"the watch could not read {x}, {since_words(now, s.get('since'))}. {step}") for x in s.get("unread") or []])


def session_copy(host: Host, data: dict) -> list[tuple[int, str]]:
    """R292 (G4.13): the copy the watch runs against this plugin's tool."""
    copy = tool_copy(data)
    text = host.read(copy)
    m = re.search(r'^VERSION = "(\d+\.\d+\.\d+)"', text or "", re.M)
    if not m:
        return [(2, f"could not read the version of the copy the watch runs ({copy}). " + SAY.format("minions status"))]
    theirs = m.group(1)
    if tuple(int(x) for x in theirs.split(".")) < tuple(int(x) for x in VERSION.split(".")):
        return [(3, f"the watch here runs version {theirs} and this skill is {VERSION}. " + step_of(on_windows(data), "minions setup"))]
    return []


def session_hooks(host: Host, repo: str, mine: dict) -> list[tuple[int, str]]:
    """R307 (G4.15): the job hooks on this computer against this plugin's tool."""
    kind, what = hooks_read(host, repo, mine) if mine.get("unit") else ("ours", "")
    if kind == "older":
        return [(3, f"the job hooks for {repo} here are an older version's, and this skill is {VERSION}. "
                 + SAY.format(f"minions setup {repo}"))]
    if kind == "other":
        return [(2, f"whether the job hooks for {repo} are this version's is not known: {what}. "
                 + SAY.format("minions status"))]
    return []


CATALOG_OLD_S = 7 * 86400  # R293: a catalog's copy older than this does not show a newer release


def version_of(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in text.split("."))


def session_release(host: Host, now: dt.datetime) -> list[tuple[int, str]]:
    """R293 (G10.3): the version tag that the copy of our catalog on this computer names for this plugin, against this
    tool. Claude Code keeps that copy and the time it was last refreshed; nothing is fetched here. A tool that does not
    run from Claude Code's plugin cache (a clone) has no catalog."""
    src = skill_from(__file__)
    if not src.get("plugin"):
        return []
    name, catalog = src["plugin"].rsplit("@", 1)
    step = SAY.format("minions update")
    known = os.path.join(os.path.dirname(src["list"]), "known_marketplaces.json")
    path = known
    try:
        kept = json.loads(host.read(known) or "")[catalog]
        path = os.path.join(kept["installLocation"], ".claude-plugin", "marketplace.json")
        (entry,) = [x for x in json.loads(host.read(path) or "")["plugins"] if x.get("name") == name]
        tag = re.fullmatch(r"v(\d+\.\d+\.\d+)", entry["source"]["ref"]).group(1)
        refreshed = parse_stamp(re.sub(r"\.\d+Z$", "Z", kept["lastUpdated"]))
        age = (now - refreshed).total_seconds()
    except (ValueError, KeyError, TypeError, AttributeError):
        return [(4, f"could not read whether a newer release of this skill is out ({path}). {step}")]
    if version_of(tag) > version_of(VERSION):
        return [(4, f"version {tag} of this skill is out, and {VERSION} is the one here. {step}")]
    if age > CATALOG_OLD_S:
        return [(4, f"the list of releases on this computer is {int(age // 86400)} days old, so a newer release of this "
                 f"skill cannot be seen. {step}")]
    return []


def session_parts(host: Host) -> list[tuple[int, str]]:
    """What is stopped (0), held (1), not read (2), behind the plugin (3) or behind the releases (4), the worst first;
    [] only when every read here answered and all was well, or when this tool has set nothing up here. Reads this
    computer only: no gh, no network, no admin rights, no lock taken or waited for, nothing made."""
    path = state_path(host)
    data, why = read_record_file(path)
    if why:
        return [(0, f"could not read this tool's record, {path} ({why}), so the watch does nothing for the runners here. "
                 + SAY.format("minions status"))]
    if data is None:
        copy, copy_why = there_or_why(copy_path(host))  # never silence for a copy that could not be read
        if copy is None:
            return [(2, f"this tool's record, {path}, is not there, and whether its second copy, {copy_path(host)}, is there "
                     f"could not be read ({copy_why}). " + SAY.format("minions status"))]
        # Another account's watch on a shared computer is not this person's: its unit names whose it is.
        if host.system() == "Windows":  # G8.56: one folder for this computer, so it may be another account's: not said
            left = copy_path(host) if copy else ""
        else:
            unit = unit_path(f"{WATCH_UNIT}.service")
            owners = re.findall(r"^User=(.*)$", host.read(unit) or "", re.M)
            left = copy_path(host) if copy else unit if host.account() in owners else ""
        return [(0, f"this tool's record, {path}, is not there, and {left} is, so what it set up here is not known. "
                 + SAY.format("minions status"))] if left else []
    data = load_state(host)
    now, found = host.now(), []
    for repo in sorted(data.get("setting_up") or {}):
        found.append((1, f"a setup of {repo} has not ended here. If it does not run in another terminal now, your next "
                      f"step: say \"minions setup {repo}\" here"))
    runners = data.get("runners") or {}
    if runners:
        found += session_watch(host, data, now)
        for repo in sorted(runners):
            found += session_runner(host, data, repo, runners[repo], now)
        found += session_set_up(data, now)
        found += session_copy(host, data)
        if not on_windows(data):  # R307: the job hooks this reads are Linux's; Windows' are another road
            for repo in sorted(runners):
                found += session_hooks(host, repo, runners[repo])
        found += session_release(host, now)
    return sorted(found, key=lambda x: x[0])


def session_words(found: list[tuple[int, str]]) -> str:
    """One line; "" when there is nothing to say."""
    if not found:
        return ""
    more = len(found) - 1
    text = f"Repo Minions: {found[0][1]}" + (f". And {more} more: \"minions status\" names each" if more else "")
    return plain(" ".join(words_of(text)))[0]


def session_said(folder: str | None, session: str, line: str, day: str = "") -> bool:
    """True when this session has this line already (R293: on this day, where a newer release is in it). Kept in the
    folder Claude Code gives this plugin for its data. What cannot be read or written there is no reason to keep a line
    back: it comes again."""
    if not folder or not session:
        return False
    path, fd = os.path.join(folder, "session-lines.json"), None
    if not line and not os.path.lexists(path):
        return False  # nothing said and nothing to say: nothing is made
    try:
        os.makedirs(folder, exist_ok=True)
        fd = os.open(os.path.join(folder, "session-lines.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        end = time.monotonic() + SESSION_LOCK_S
        while time.monotonic() < end and lock_try(fd)[0] == "held":  # R372: sessions that start together write one after the other
            time.sleep(0.02)
    except OSError:
        pass  # no lock is no reason to keep a line back
    try:
        return session_kept(path, session, line, day)
    finally:
        if fd is not None:
            os.close(fd)


def session_kept(path: str, session: str, line: str, day: str) -> bool:
    """session_said's file, read and written by one session at a time."""
    try:
        with open(path, encoding="utf-8") as f:
            kept = json.load(f)
        kept = [x for x in kept if isinstance(x, list) and len(x) == 2]
    except (OSError, ValueError, TypeError):
        kept = []
    same = re.sub(r"(\d+ h )?\d+ min", "", line)  # only more time gone by is no other line
    mark = hashlib.sha256((day + same).encode("utf-8", "replace")).hexdigest() if line else ""
    if [session, mark] in kept:
        return True
    if not line and session not in [x[0] for x in kept]:
        return False  # nothing said and nothing to say: nothing is written
    kept = ([x for x in kept if x[0] != session] + [[session, mark]])[-SESSION_KEPT:]
    tmp = f"{path}.{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(kept, f)
        os.replace(tmp, path)
    except OSError:
        pass
    return False


def no_person(env) -> bool:
    """R251: a session with no person in it, by Claude Code's own facts (seen, each from the session's own record:
    print mode says attended 0 and entrypoint sdk-cli on 2.1.348, a terminal 1 and cli on 2.1.346). A fact that is
    not there is not read as "no person"."""
    return env.get("CLAUDE_CODE_SESSION_ATTENDED") == "0" or (env.get("CLAUDE_CODE_ENTRYPOINT") or "").startswith("sdk")


def session_start(host: Host, out, given=None) -> int:
    """G5.31: run by the plugin's hook. Always ends 0 and prints one JSON object or nothing: an error of this
    command is said as "could not read", never as a failed hook and never as silence."""
    if no_person(host.environ()):
        return EXIT_OK
    lock, done = threading.Lock(), []

    def say(line: str) -> None:
        with lock:
            if done:
                return
            done.append(True)
            if line:
                out.write(json.dumps({"systemMessage": line}) + "\n")
                out.flush()

    def too_long() -> None:
        try:
            say("Repo Minions: could not read how it stands on this computer: the reads did not end within "
                f"{SESSION_ALL_S} seconds. " + SAY.format("minions status"))
        finally:  # R387: also where nobody reads the line any more
            os._exit(EXIT_OK)  # the read that hangs cannot be ended from here

    end = threading.Timer(SESSION_ALL_S, too_long)
    end.daemon = True
    end.start()
    try:
        host.read_by = (time.monotonic() + SESSION_READS_S, SESSION_ONE_READ_S)
        day = ""
        try:
            found = session_parts(host)
            line = session_words(found)
            if any(kind == 4 for kind, _ in found):
                day = host.now().astimezone().strftime("%Y-%m-%d")  # by this computer's own clock
        except Exception as e:  # noqa: BLE001 -- never a silence, never a failed hook
            line = plain(f"Repo Minions: could not read how it stands on this computer ({type(e).__name__}). "
                         + SAY.format("minions status"))[0]
        try:
            given = given or sys.stdin
            asked = {} if given.isatty() else json.loads(given.read() or "{}")
            session = str(asked.get("session_id") or "") if isinstance(asked, dict) else ""
        except (OSError, ValueError):
            session = ""
        if session_said(host.environ().get("CLAUDE_PLUGIN_DATA"), session, line, day):
            line = ""
        say(own_clock(line))  # R376: session_said has compared it as it was, so a change of zone brings no line again
    finally:
        end.cancel()
    return EXIT_OK


def main(argv: list[str] | None = None, host: Host | None = None, out=None, gh: GitHub | None = None) -> int:
    """G8.3's table: the command's own code (0, 2, 3, 4); 64 typed wrong; 1 the tool failed; 130 interrupted."""
    argv = sys.argv[1:] if argv is None else argv
    a = parser().parse_args(argv)
    host = host or Host()
    out = out or sys.stdout
    HOME_NAMED[0] = ""
    umask_floor()  # R134: before anything else
    stdin_forgiving()  # R242: next, before anything is read from standard input
    streams_utf8()  # R258: next, before any line, so the lines below come through whole on Windows too
    never_from_here(os.environ)  # G8.51: before any program is started
    if a.cmd == "session":  # R291: the plugin's hook; it says nothing where this version sets nothing up
        return session_start(host, out)
    host.own_step, host.own_steps = "", []  # R233: no step of this command yet
    code = not_set_up_stop(host, out)  # R299: every command: look would ready the person for a setup
    if code is not None:  # that can only stop, and status would name it as the next step. R271: before the Python
        return code  # check, which would send a person on a Mac to install a newer Python for nothing
    if sys.version_info < PYTHON_FLOOR:  # R95: before any step, so nothing is made that this Python cannot finish
        say_lines((windows_floor_line if host.system() == "Windows" else python_floor_line)(sys.version_info), out)
        return EXIT_STOP
    if getattr(a, "repo", None) == PLACEHOLDER:  # R193: a step pasted as printed, its placeholder left in it
        say_lines(f"stop {PLACEHOLDER} is the placeholder of a step this tool printed: run that step again "
                  f"{PLACE_WORDS}. Nothing was changed, on this computer or on GitHub", out)
        return EXIT_STOP
    if a.cmd in HOME_VERBS:  # R398
        if a.home is not None:
            why = home_named_stop(host, a.home)
            if why:
                say_lines(f"stop {why}. Nothing was changed, on this computer or on GitHub", out)
                return EXIT_STOP
            host.home_at = os.path.abspath(a.home)
        host.typed = " ".join(shell_word(x) for x in argv)
        HOME_NAMED[0] = host.home() if moved_home(host)[0] and (a.home is not None or moved_home(host)[0] == "another") else ""
    try:
        if a.cmd == "look":
            return look(a.repo, a.start_test, host=host, gh=gh, out=out, show_names=a.show_names,
                        delete_start_runs=a.delete_start_runs)
        if a.cmd == "setup":
            return setup(a.repo, host=host, limits=a.limits, beside_live=a.beside_live, updates=a.updates)
        if a.cmd == "drain":
            if not a.repo and not a.restart:
                parser().error("drain needs owner/name, or --restart")
            return drain(a.repo, stop=a.stop, wait_s=max(0, a.wait_minutes) * 60, host=host, restart=a.restart)
        if a.cmd == "resume":
            return resume(a.repo, host=host, private_again=a.private_again, on_battery=a.on_battery)
        if a.cmd == "status":
            return status(a.repo, host=host, wait_warn_s=max(0, a.wait_warn_minutes) * 60, rerun=a.rerun)
        if a.cmd == "watch":
            return watch(host=host)
        if a.cmd == "move":
            return move(a.repo, verify=a.verify, include=a.include_job, host=host)
        if a.cmd == "doctor":
            return doctor(a.repo, host=host)
        if a.cmd == "restore":
            return restore(host=host, out=out)
        if a.cmd == "uninstall":
            if not a.repo and not a.everything:
                parser().error("uninstall needs owner/name, or --all")
            return uninstall(a.repo, everything=a.everything, wait_s=max(0, a.wait_minutes) * 60, host=host, gh=gh,
                          out=out, delete_record=a.delete_record)
        return EXIT_USAGE
    except KeyboardInterrupt as e:
        at_work = getattr(e, "admin_step", None)  # R300
        step = host.own_step  # R233: never the journal's last line, which may be the watch's
        when = f"during: {step}" if step else "before this command wrote a step of its own"
        try:
            journal(host, "interrupted", f"by you, {when}")
        except OSError:
            pass
        say_lines(f"stop interrupted by you {when}. " + (
            step_stop(at_work)[:1].upper() + step_stop(at_work)[1:] if at_work else
            "Run the same command again; " + (f"{C0}uninstall OWNER/REPO{C1} undoes a half-done setup" if host.system() == "Windows"
                                              else "doctor finishes or undoes a half-done step")), out)
        return EXIT_INTERRUPTED
    except Exception as e:  # noqa: BLE001 -- G8.3: an error the tool did not expect still ends in one clear line
        say_lines(f"stop the tool itself failed: {type(e).__name__}: {e}. The journal's last step: "
                  f"{last_journal_step(host)}", out)
        return EXIT_FAILED


def null_for_closed_streams() -> None:
    """R252: a stream closed before the run (`>&-`) starts as None in Python, and a write to None is no OSError. It
    gets a writer on the null device before the first line: its words are dropped and the command keeps its own code.
    The null device also takes the closed descriptor, so a program the tool starts gets it there."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            try:
                setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
            except OSError:
                pass


if __name__ == "__main__":
    null_for_closed_streams()
    try:
        _code = main()
    except SystemExit as _e:  # argparse's own exits (--help, typed wrong): their code, after the same flush
        _code = _e.code
    end_output()  # R252: Python's own flush at exit never meets a reader that stopped
    sys.exit(_code)
