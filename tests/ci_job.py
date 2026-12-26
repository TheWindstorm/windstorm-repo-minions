"""R341: what the jobs of .github/workflows/tests.yml run. It runs every test file whole, each in a process of its own,
and reads each outcome against PROMISES.json. A job is red only for a FAULT: a test of a built row that failed, a failing
test no row names, a file that ended before its runner's summary, the gate's own error, or a skip that gives neither of the
two kinds of reason (see windows_waits.py). What a later version owes is OWED: printed on every run by its row, not red.

    python tests/ci_job.py ROOT LOGS     ROOT: this project's folder; LOGS: a folder for one log per test file

Exit 0 with no fault, 1 with one or more, each printed as a line that starts with ::error::. A file runs as when a person
types `python tests/test_x.py -v`, but for one thing: it gets a temporary folder of its own, and what it leaves there, or
beside it under a name our tests give, is a fault (row R393)."""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

from windows_waits import SYSTEMS, system_here

LINE = re.compile(r"^\s*(test_\w+) \([^)]*\).* \.\.\. skipped (['\"].*)$")  # a test, or a part of one, skipped
NAME = re.compile(r"^(test_\w+) \([^)]*\)$")  # a test with a description: its outcome ends the next line
NEXT = re.compile(r"^.* \.\.\. skipped (['\"].*)$")
HEAD = re.compile(r"^(FAIL|ERROR): (.*)$")
CODON = re.compile(r"^test_(INV|G)([0-9]+)(?:_([0-9]+))?(?:_|$)")
WAITS = re.compile(r"^not on Windows until ([0-9.]+): row (R[0-9]+)$")
NOT_FOR = re.compile(r"^not for ([A-Za-z0-9]+): \S")
OURS = ("minions-", "lock-home-", "strand-pycache-")  # how the folders this project's tests make begin
KNOWN_RED = ("the gate's own line says FAILED, and this job is not red for it: each test behind it is a known one, owed to a later "
             "version by its row in the list above")
UNASKED = re.compile(r"^gate: (test_\w+) did not pass, so no row was asked")


def version(text: str) -> tuple:
    return tuple(int(x) for x in text.split("."))


def systems_of(row: dict) -> set:
    """The systems a row's promise is about, from its own words. A promise that opens with its systems ("On Linux and
    macOS, ...") is about those. Any other is about Linux, where this tool runs, and each system it names."""
    names = "|".join(SYSTEMS.values())
    m = re.match(rf"On ((?:{names})(?:(?:, | and |, and )(?:{names}))*)\b", row["promise"])
    if m:
        return set(re.findall(names, m.group(1)))
    return {"Linux"} | set(re.findall(rf"\b(?:{names})\b", row["promise"]))


def rows_of(test: str, rows: dict) -> list:
    """The rows a test belongs to: those that name it, else those of the codon in its name."""
    named = [r for r in rows.values() if r.get("test") == test]
    m = CODON.match(test)
    if named or not m:
        return named
    codon = m.group(1) + m.group(2) + ("." + m.group(3) if m.group(3) else "")
    return [r for r in rows.values() if r["codon"] == codon]


def read_log(text: str, code) -> dict:
    """What one file's run says of itself: the names that failed, the skips with their reasons, and each thing that could
    not be read. The counts of the runner's own last line must meet the names read above it."""
    out = {"ran": None, "failed": [], "skipped": [], "problems": []}
    lines = text.replace("\r", "").split("\n")
    at = [i for i, x in enumerate(lines) if re.match(r"^Ran [0-9]+ tests? in ", x)]
    end = next((x for x in lines[at[-1] + 1:] if x.strip()), "") if at else ""
    if not re.match(r"^(OK|FAILED)( \(.*\))?$", end):
        out["problems"].append(f"ended without its runner's summary (exit {code}): a run that ends early is not a pass")
        return out
    out["ran"] = int(lines[at[-1]].split()[1])
    counts = {k: int(n) for k, n in re.findall(r"([a-z][a-z ]*)=([0-9]+)", end)}
    for i, x in enumerate(lines[:at[-1]]):
        m = LINE.match(x)
        if not m and i and NAME.match(lines[i - 1]) and NEXT.match(x):
            m = re.match(r"(?s)^(test_\w+) .*? \.\.\. skipped (['\"].*)$", lines[i - 1] + "\n" + x)
        if m:
            try:
                out["skipped"].append((m.group(1), str(ast.literal_eval(m.group(2)))))
            except (SyntaxError, ValueError):
                pass  # not a reason the runner wrote: the count below says one is missing
        m = HEAD.match(x)
        if m and i and lines[i - 1] == "=" * 70:
            name = re.match(r"(test_\w+) \(", m.group(2))
            if name:
                out["failed"].append(name.group(1))
            else:
                out["failed"].append("")
                out["problems"].append(f"an error under no test's name: {m.group(2)}")
    for kind, want, got in (("failed", counts.pop("failures", 0) + counts.pop("errors", 0), len(out["failed"])),
                            ("skipped", counts.pop("skipped", 0), len(out["skipped"]))):
        if want != got:
            out["problems"].append(f"its summary counts {want} {kind}, and {got} could be read by name")
    out["problems"] += [f"{n} {kind}: this project uses no such mark" for kind, n in counts.items()]
    return out


def sort(test: str, why, rows: dict, now: tuple, system: str) -> tuple:
    """One outcome that is not a pass: ("owed", its row), ("not for", None) or ("fault", what is wrong). `why` is the
    reason of a skip, None for a failure."""
    own = rows_of(test, rows)
    if why is None:
        built = [r for r in own if r.get("test")]
        if not own:
            return "fault", f"{test} failed: no row names it"
        if built:
            return "fault", f"{test} failed: row {', '.join(r['id'] for r in built)} is built"
        late = [r for r in own if version(r["ship_in"]) <= now]
        if late:
            return "fault", f"{test} failed: row {late[0]['id']} was due in {late[0]['ship_in']}"
        return "owed", own[0]
    m = WAITS.match(why)
    if m:
        row = rows.get(m.group(2))
        if system != "Windows":
            return "fault", f"{test} was skipped as not on Windows, and it ran on {system}"
        if row is None:
            return "fault", f"{test} was skipped: row {m.group(2)} is not in PROMISES.json"
        if row.get("test"):
            return "fault", f"{test} was skipped: it waits for row {row['id']}, which is built"
        if version(row["ship_in"]) <= now:
            return "fault", f"{test} was skipped: row {row['id']} was due in {row['ship_in']}"
        return "owed", row
    m = NOT_FOR.match(why)
    if not m:
        return "fault", (f"{test} was skipped, and its reason says neither the open row it waits for nor that it is not for "
                         f"this system: {why}")
    if m.group(1) != system:
        return "fault", f"{test} was skipped as not for {m.group(1)}, and it ran on {system}"
    wrong = not_for_fault(test, system, rows)
    return ("fault", f"{test} was skipped as not for {system}: {wrong}") if wrong else ("not for", None)


def not_for_fault(test: str, system: str, rows: dict) -> str:
    """Why a test may not say "not for SYSTEM" ("" when it may): no row names it, or its row names that system."""
    own = rows_of(test, rows)
    if not own:
        return "no row names it"
    return next((f"row {r['id']} names {system}" for r in own if system in systems_of(r)), "")


def gate_faults(text: str, got: dict, owed_tests: set, only_owed: bool) -> list:
    """The gate's own line, the last of its log as it stands (row R339). FAILED is no fault only where each cause it gives
    is owed: the tests of its own file that failed, and the readers that did not pass."""
    lines = [x for x in text.replace("\r", "").split("\n") if x.strip()]
    last = lines[-1] if lines else ""
    if last.startswith("gate: passed: "):
        return []
    if not last.startswith("gate: FAILED: "):
        return ["the gate's own last line is not there: it did not run to its end"]
    unasked = [m.group(1) for m in map(UNASKED.match, lines) if m]
    out = [f"the gate says {x} did not pass, and nothing owed explains it" for x in unasked if x not in owed_tests]
    if not out and only_owed and not unasked and not got["failed"]:
        out.append(f"the gate's last line is \"{last}\", and nothing above says why")
    return out


def names_in(folder: str, begins=("",)) -> set:
    """The names in a folder that begin so. A folder that cannot be read raises: it is not an empty one."""
    return {x for x in os.listdir(folder) if x.startswith(tuple(begins))}


def run_and_look(path: str, root: str, log: str) -> tuple:
    """One test file in a temporary folder of its own: (its text, its exit, what it left behind, in words). Only that one
    folder is taken away. What is new beside it under our names is named and stays: it may be another run's."""
    start = tempfile.gettempdir()
    before = names_in(start, OURS)
    own = tempfile.mkdtemp(prefix="minions-run-", dir=start)
    left = []
    try:
        text, code = run_file(path, root, log, dict(os.environ, TMPDIR=own, TEMP=own, TMP=own))
        try:
            beside = names_in(start, OURS) - before - {os.path.basename(own)}
            for where, names in (("its temporary folder", names_in(own)), (start, beside)):
                if names:
                    left.append(f"left {len(names)} behind in {where}: {', '.join(sorted(names))}")
        except OSError as e:
            left.append(f"what it left behind could not be read: {e}")
    finally:
        shutil.rmtree(own, ignore_errors=True)
    if os.path.lexists(own):
        left.append(f"its temporary folder {own} could not be taken away")
    return text, code, left


def run_file(path: str, root: str, log: str, env: dict) -> tuple:
    """One test file, each line printed as it comes and kept in its log: (its text, its exit)."""
    kept = []
    with open(log, "w", encoding="utf-8", newline="\n") as f:
        with subprocess.Popen([sys.executable, path, "-v"], cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=env) as p:
            for raw in p.stdout:
                line = raw.decode("utf-8", "replace").replace("\r", "")
                kept.append(line)
                f.write(line)
                print(line, end="", flush=True)
    return "".join(kept), p.returncode


def promises(root: str) -> tuple:
    """The rows of this project's promises by id, and the version its tool is at."""
    with open(os.path.join(root, "PROMISES.json"), encoding="utf-8") as f:
        rows = {r["id"]: r for r in json.load(f)["rows"]}
    with open(os.path.join(root, "scripts", "minions.py"), encoding="utf-8") as f:
        return rows, version(re.search(r'^VERSION = "([0-9.]+)"', f.read(), re.M).group(1))


def main(argv, system: str = "") -> int:
    root, logs = os.path.abspath(argv[0]), os.path.abspath(argv[1])
    system = system or system_here()
    rows, now = promises(root)
    owed, aside, faults, gate_red = {}, [], [], False
    files = sorted(x for x in os.listdir(os.path.join(root, "tests")) if re.match(r"test_.*\.py$", x))
    if "test_strand.py" not in files:
        faults.append("tests/test_strand.py, the gate, is not there")
    for name in files:
        text, code, left = run_and_look(os.path.join("tests", name), root, os.path.join(logs, name + ".log"))
        got, before, owed_here = read_log(text, code), len(faults), set()
        faults += [f"{name} {x}" if x.startswith("ended ") else f"{name}: {x}" for x in got["problems"]]
        for test, why in dict.fromkeys([(t, None) for t in got["failed"] if t] + got["skipped"]):
            kind, what = sort(test, why, rows, now, system)
            if kind == "fault":
                faults.append(f"{name}: {what}")
            elif kind == "owed":
                owed.setdefault(what["id"], []).append(f"{test} {'failed' if why is None else 'not run here'}")
                owed_here.add(test)
            else:
                aside.append(test)
        if name == "test_strand.py" and got["ran"] is not None:
            gate_red = text.rstrip().split("\n")[-1].startswith("gate: FAILED: ")
            faults += [f"{name}: {x}" for x in gate_faults(text, got, owed_here, len(faults) == before)]
        elif code != 0 and got["ran"] is not None and not got["failed"] and not got["problems"]:
            faults.append(f"{name}: exit {code}, though its summary names no failure")
        faults += [f"{name}: {x}" for x in left]
    print(f"\n{len(files)} test files run whole on {system}, at version {'.'.join(map(str, now))}")
    print(f"owed, not a fault ({sum(map(len, owed.values()))}):")
    for i in sorted(owed, key=lambda x: int(x[1:])):
        print(f"  {i}, due in {rows[i]['ship_in']} ({len(owed[i])}): " + ", ".join(owed[i]))
    if aside:
        print(f"not for {system} ({len(aside)}): " + ", ".join(aside))
    if gate_red and not faults:
        print(KNOWN_RED)
    print(f"faults ({len(faults)}):")
    for x in faults:
        print(f"::error::{x}")
    sys.stdout.flush()
    return 1 if faults else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python tests/ci_job.py ROOT LOGS")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # a Windows console's code page holds less
    sys.exit(main(sys.argv[1:]))
