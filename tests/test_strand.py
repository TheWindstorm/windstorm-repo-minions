"""The strand checks: the plan, PROMISES.json and the tests agree.

Standard library only. Run: python tests/test_strand.py -v

- Every test the plan names exists, and every codon test has a codon in the plan.
- No codon is used for two claims.
- PROMISES.json: a version is refused while a row due in it has no test, and the version after it is refused
  until the row says where it was proven on a real machine.

Until the plan exists (it comes in its own pull request) the plan is read as empty, so these checks pass only
while no row and no codon test exists either.
"""
import sys  # R263: first, before anything else is imported

R263_PREFIX = ""  # R263: the gate's own folder for byte-code, where a Python keeps byte-code apart from the sources
if sys.pycache_prefix is not None:
    # R263 (seen 2026-12-09 on a Mac test account, macOS 13.7.8; read again 2026-12-10): Apple's python3 3.9.6 keeps
    # byte-code under the person's home (~/Library/Caches/com.apple.python) in every run without -E or -I. It is built
    # into that Python, so every child it starts does the same unless PYTHONPYCACHEPREFIX names another place. So,
    # before anything else is imported, nothing is written; then this run's byte-code, and every child's, goes to a
    # folder of the gate's own, removed at its end. The guard that watches the home stays as strict as it is.
    _WRITE, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    import os
    import tempfile
    if not os.path.basename(sys.pycache_prefix).startswith("strand-pycache-"):  # not when collect() loads it again
        R263_PREFIX = sys.pycache_prefix = os.environ["PYTHONPYCACHEPREFIX"] = tempfile.mkdtemp(prefix="strand-pycache-")
    sys.dont_write_bytecode = _WRITE
import ast
import atexit
import collections
import contextlib
import datetime
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import textwrap
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import machine_guard  # noqa: E402  rule 17 (R142): first, so no test here reaches this machine
import ci_job  # noqa: E402  R341: what the CI jobs run; its sorter is read here
import released  # noqa: E402  R385: what the newest release held, and whether this tree still does
import version_places  # noqa: E402  R194: the gates' reads of a version from a name, one place
from held_process import Held  # noqa: E402  R405: a process whose number a test read
import windows_waits  # noqa: E402  R289: the one mark of a test that waits for Windows support
from windows_waits import not_for  # noqa: E402  R289, R341: the mark of a test not run here

if R263_PREFIX:
    atexit.register(shutil.rmtree, R263_PREFIX, True)  # R263: the gate's own byte-code folder goes at its end

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAN = os.path.join(ROOT, "DNA-STRAND-MASTER-PLAN.md")
TESTS = os.path.join(ROOT, "tests")


def fread(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def jload(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def plan_text():
    return fread(PLAN) if os.path.exists(PLAN) else ""


# The tool's own version line. The gates read their version from here (row R227): it stands in every tree they run on.
VERSION_LINE = re.compile(r'^VERSION = "(\d+)\.(\d+)\.(\d+)"$', re.M)


def version_of(text: str) -> tuple:
    """The version a text of scripts/minions.py names. No line, two lines, or 0.0.0 is no version: the gate fails, it
    does not take one that refuses nothing."""
    found = VERSION_LINE.findall(text or "")
    if len(found) != 1:
        raise AssertionError(f"scripts/minions.py: the gates need its one line VERSION = \"X.Y.Z\" and {len(found)} of them were read")
    got = tuple(int(x) for x in found[0])
    if got == (0, 0, 0):
        raise AssertionError("scripts/minions.py names version 0.0.0, which no gate can judge by")
    return got


def version(root: str = ROOT) -> tuple:
    """The version being built: the tool's own. A tree without it, or where it cannot be read, fails the gates."""
    path = os.path.join(root, "scripts", "minions.py")
    try:
        text = fread(path)
    except (OSError, UnicodeDecodeError) as e:
        raise AssertionError(f"{path}: the gates could not read their version ({type(e).__name__})") from e
    got = version_of(text)
    manifest = os.path.join(root, ".claude-plugin", "plugin.json")
    if os.path.lexists(manifest):  # no tree has had one yet; where one stands it names the same version
        try:
            named = jload(manifest)["version"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise AssertionError(f"{manifest}: its version could not be read ({type(e).__name__})") from e
        if named != ".".join(map(str, got)):
            raise AssertionError(f"{manifest} names version {named}, scripts/minions.py {'.'.join(map(str, got))}")
    return got


# Rows of 0.1.0 that shipped with no proven line and are being read one by one.
BEING_READ = frozenset()
BEING_READ_AT = (0, 1, 1)  # honoured at this version and at no other


def being_read_faults(ids) -> list:
    """The list only shrinks: an id that was not on it when it was made, or more ids than it was made with."""
    made = {"R129", "R130", "R133", "R136", "R139", "R143", "R144", "R145", "R146", "R147", "R154", "R160", "R168", "R172",
            "R174", "R175", "R179", "R181", "R182", "R193", "R195", "R197", "R200", "R202", "R204", "R205", "R208", "R210"}
    out = [f"{i}: was not on the list of rows being read when it was made" for i in sorted(set(ids) - made)]
    if len(ids) > 28:
        out.append(f"the list of rows being read holds {len(ids)}, more than the 28 it was made with")
    return out


def not_proven_faults(rows, ver, listed=BEING_READ) -> list:
    """What the proof gate refuses at a version. Rows on the list above are let stand at the one version it names, and
    only there; a row on the list that is no longer owed fails too, so the list is taken down as it is cleared."""
    owed = not_proven_after(rows, ver)
    ids = {x.split()[0] for x in owed}
    if ver == BEING_READ_AT:
        out = [x for x in owed if x.split()[0] not in listed]
        return out + [f"{i}: on the list of rows being read and no longer owed, so it leaves the list" for i in sorted(listed - ids)]
    return owed


def all_test_names():
    """Every test written in a test file. A name that stands only in a text, or inside another test, is one that test
    plants for itself."""
    names = set()
    todo = [ast.parse(fread(os.path.join(TESTS, name))) for name in sorted(os.listdir(TESTS))
            if name.startswith("test_") and name.endswith(".py")]
    while todo:
        for x in ast.iter_child_nodes(todo.pop()):
            if not isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)):
                todo.append(x)
            elif x.name.startswith("test_"):
                names.add(x.name)
    return names


def collect(path: str) -> list:
    """The tests the unittest runner collects from one file: what `python <file>` would run."""
    loader = unittest.TestLoader()
    suite = loader.discover(os.path.dirname(path), pattern=os.path.basename(path), top_level_dir=os.path.dirname(path))
    out, todo = [], [suite]
    while todo:
        s = todo.pop()
        for x in s:
            (todo.append(x) if isinstance(x, unittest.TestSuite) else out.append(x))
    return out


def names_that_ran(tests_dir: str = TESTS) -> set:
    """G9.6: names of the tests the runner collects AND runs to a pass. A name found only as text is not a test.

    This file's own tests are not read here: they count only from this run's own result (OWN_PASSED, R184).
    Every other test file is run in its own process, with its output kept quiet.
    """
    ran = set()
    for name in sorted(os.listdir(tests_dir)):
        if not (name.startswith("test_") and name.endswith(".py")):
            continue
        if os.path.abspath(os.path.join(tests_dir, name)) == os.path.abspath(__file__):
            continue  # R184: a test of this file collected is not a test passed; GateResult counts these
        # R169 (the gate recipe's ninth case): each other file runs in its OWN process, and what it ran is read from
        # the outcome that process writes only once its whole run has ended. A process that ended early (a test, or
        # the tool under test, calling os._exit(0); a parent leaving after a fork) wrote none: nothing of it counts,
        # and the gate fails, whatever that exit was. Outcomes come from the runner's own result (addSuccess), never
        # from report text a test can write into (the eighth case).
        # R249: it starts at the head of a group of its own and writes to a file, never a pipe; at the gate's limit
        # every process of that group is stopped, the file is named, and nothing of it counts.
        # R283: while it runs, what ends the gate (a signal it can catch, or its own error) ends that group first.
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "outcome.json")
            with open(os.path.join(d, "output.txt"), "wb") as said, GateStopped() as stopped:
                try:
                    group = OwnGroup([sys.executable, "-c", OUTCOME_RUNNER, tests_dir, name, out], said)
                except GroupNotMade as e:
                    NOT_COUNTED.append(f"{name}: the gate could not start it at the head of a group of its own here "
                                       f"({e}), so none of its tests counts as passed (R249)")
                    continue
                try:
                    stopped.ends(group)
                    code = group.wait(name, FILE_LIMIT)
                finally:
                    group.close(name)
            if not os.path.exists(out):
                raise AssertionError(f"{name} ended before its run finished (exit {code}, no outcome written): "
                                     "an early end is never a pass (R169)")
            got = jload(out)
        ran |= set(got["passed"])
        note_skips(name, got["skipped"], {test for test, *_ in got.get("failed", [])}, *ci_job.promises(ROOT))
        LEFT_OPEN.extend(f"{name}: {x}" for x in got.get("left_open", []))  # R177
        for test, where, text, cut in got.get("failed", []):  # R226: why a test of that file did not pass, kept
            FAILED_THERE.setdefault(test, []).append(f"{name}: {where} did not pass; the last {cut} characters of "
                                                     f"its message:\n{text}")
    return ran


class GroupNotMade(Exception):
    """R249: the gate could not start a test file at the head of a group of its own on this system."""


class OwnGroup:
    """R249: one test file's process, started at the head of a group of its own, its output to an open file (never a
    pipe, so once it is stopped nothing is left to wait on). Linux and macOS: a new session, whose id is the head's
    pid. Windows: a Job Object the process is put into while it is still suspended, before it runs a line, so every
    process it starts is in the job too; closing the job ends any of them still running."""

    def __init__(self, argv, out):
        self.job = None
        if os.name != "nt":
            try:
                self.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                             start_new_session=True)
            except OSError as e:  # R282: the start itself refused, such as a system that allows no new session
                raise GroupNotMade(f"{type(e).__name__}: {e}") from e
            return
        import ctypes
        k, nt, limits = _windows_job_calls()
        job = k.CreateJobObjectW(None, None)
        if not job:
            raise GroupNotMade(f"CreateJobObjectW failed, Windows error {ctypes.get_last_error()}")
        try:
            info = limits()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):  # extended limits
                raise GroupNotMade(f"SetInformationJobObject failed, Windows error {ctypes.get_last_error()}")
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                    creationflags=0x4)  # CREATE_SUSPENDED
            try:
                if not k.AssignProcessToJobObject(job, int(proc._handle)):
                    raise GroupNotMade(f"AssignProcessToJobObject failed, Windows error {ctypes.get_last_error()}")
                status = nt.NtResumeProcess(int(proc._handle))
                if status != 0:
                    raise GroupNotMade(f"NtResumeProcess failed, status {status:#x}")
            except GroupNotMade:
                proc.kill()  # it never ran a line: it was still suspended
                proc.wait(timeout=60)
                raise
        except BaseException:
            k.CloseHandle(job)
            raise
        self.proc, self.job, self.k = proc, job, k

    def wait(self, name: str, limit: int) -> int:
        """The head's exit code once it ends; at the limit every process of the group is stopped and the file named."""
        try:
            return self.proc.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            pass
        # the head has not been waited on, so on Linux and macOS the group's id is still its own
        if self.job:
            self.k.TerminateJobObject(self.job, 1)
        else:
            end_group(self.proc.pid)
        try:
            self.proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            raise AssertionError(f"{name} ran over the gate's limit of {limit} seconds, and its process had not ended "
                                 "60 seconds after it was stopped (R249): nothing of it counts") from None
        raise AssertionError(f"{name} ran over the gate's limit of {limit} seconds and was stopped, with every process "
                             "it started (R249): nothing of it counts")

    def end(self):
        """R283: on Linux and macOS, end every process of the group if its head has not ended. Once the head has been
        waited on, its id may be another process's, so nothing is sent."""
        if os.name != "nt" and self.proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):  # it ended in this moment
                end_group(self.proc.pid)

    EMPTY_LIMIT = 60  # seconds

    def emptied(self) -> str:
        """Windows: "none" once no process of the job is left, else what was read last by EMPTY_LIMIT: "some" still
        running, or "unread" (an answer not read is never taken as none). Windows ends a job's processes one by one after
        the call that ends them returns, and until each has ended it holds its files: the output file could not be
        deleted then (its error 32, seen on Windows 11 in the whole run, 2026-12-16)."""
        import ctypes
        info, end = job_accounting(), time.monotonic() + self.EMPTY_LIMIT
        while True:
            ok = self.k.QueryInformationJobObject(self.job, 1, ctypes.byref(info), ctypes.sizeof(info), None)
            if ok and info.ActiveProcesses == 0:
                return "none"
            last = "some" if ok else "unread"
            if time.monotonic() >= end:
                return last
            time.sleep(0.05)

    def close(self, name: str = "the test file"):
        if self.job:
            self.k.TerminateJobObject(self.job, 1)  # what the head left running ends here, as closing the job would end it
            left = self.emptied()
            self.k.CloseHandle(self.job)
            self.job = None
            if left != "none":
                raise AssertionError(f"{name}: " + ("processes of its job were still running" if left == "some" else
                                                    "whether every process of its job had ended could not be read")
                                     + f" {self.EMPTY_LIMIT} seconds after the job was ended (R249): nothing of it counts")
        elif self.proc.returncode is None:
            self.end()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=10)


def end_group(pgid: int) -> None:
    """R283: end every process of one group the gate made (Linux and macOS). 0 is the caller's own group, 1 stands for
    every process there is, and the gate's own group holds whoever started it: none of them is ever sent a signal."""
    import signal
    if type(pgid) is not int or pgid <= 1 or pgid == os.getpgrp():
        raise ValueError(f"the gate ends only a group it made itself, and {pgid!r} is not one (R283)")
    os.killpg(pgid, signal.SIGKILL)


# R283: the signals that end a Python process by default and that it can catch, without those of its own faults
# (a crash) and the timers and real-time ones nobody stops a run with. SIGKILL cannot be caught by any program.
STOPS = ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT", "SIGUSR1", "SIGUSR2", "SIGALRM", "SIGXCPU")


class GateStopped:
    """R283: each test file is at the head of a session of its own (R249), so what stops the gate, a Ctrl-C in its
    terminal among it, does not reach that file. On Linux and macOS, while a test file runs, each of STOPS first ends
    that file's group and then does to the gate what it did before. One that comes while the file is being started
    waits until its group is known. A signal the gate was told to ignore stays ignored. On Windows the Job Object ends
    the group when the gate ends, so nothing is done here."""

    def __init__(self):
        self.group, self.came, self.before = None, None, {}

    def __enter__(self):
        import signal
        import threading
        if os.name != "nt" and threading.current_thread() is threading.main_thread():  # only there can it be done
            for num in (getattr(signal, x) for x in STOPS if hasattr(signal, x)):
                was = signal.getsignal(num)
                if was is not None and was != signal.SIG_IGN:
                    self.before[num] = was
                    signal.signal(num, self.take)
        return self

    def ends(self, group):
        """From here on `group` is ended first; a signal that came while it was being started is done now."""
        self.group = group
        if self.came is not None:
            self.take(self.came, None)

    def take(self, num, frame):
        if self.group is None:
            self.came = num
            return
        try:
            self.group.end()
        finally:
            self.came = None
            self.do(num, frame)

    def do(self, num, frame):
        import signal
        was = self.before[num]
        if callable(was):  # for SIGINT Python's own, which raises KeyboardInterrupt
            was(num, frame)
        else:
            signal.signal(num, was)
            os.kill(os.getpid(), num)

    def __exit__(self, *_):
        import signal
        for num, was in self.before.items():
            signal.signal(num, was)
        if self.came is not None:  # it came while a start was being refused: no group was made
            self.do(self.came, None)


def job_accounting():
    """R249: JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, whose ActiveProcesses says how many processes of a job are left."""
    import ctypes

    class Accounting(ctypes.Structure):
        _fields_ = [(n, ctypes.c_int64) for n in ("TotalUserTime", "TotalKernelTime", "ThisPeriodTotalUserTime",
                                                  "ThisPeriodTotalKernelTime")] + \
                   [(n, ctypes.c_uint32) for n in ("TotalPageFaultCount", "TotalProcesses", "ActiveProcesses",
                                                   "TotalTerminatedProcesses")]
    return Accounting()


def _windows_job_calls():
    """R249: the Windows calls a Job Object needs, typed, and its extended limit structure."""
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Io(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                                   "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.QueryInformationJobObject.restype = wintypes.BOOL
    k.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.SetInformationJobObject.restype = wintypes.BOOL
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.restype = wintypes.BOOL
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.TerminateJobObject.restype = wintypes.BOOL
    k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.CloseHandle.restype = wintypes.BOOL
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    nt = ctypes.WinDLL("ntdll")
    nt.NtResumeProcess.restype = ctypes.c_long
    nt.NtResumeProcess.argtypes = [wintypes.HANDLE]
    return k, nt, Extended


def still_running(pid: int) -> bool:
    """R249: whether the process with this pid is still running; one that ended and waits to be reaped is not. It sends
    no signal: on Windows os.kill(pid, 0) would send CTRL_C_EVENT."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            return k.WaitForSingleObject(h, 0) == 0x102  # WAIT_TIMEOUT: it has not ended
        finally:
            k.CloseHandle(h)
    if os.path.isdir("/proc/self"):
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
                return f.read().rsplit(")", 1)[1].split()[0] != "Z"
        except (FileNotFoundError, ProcessLookupError):  # gone before the open, or between it and the read
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_for_file(path: str, seconds: int) -> None:
    """R283: until a planted process has written this file; past the limit the test fails."""
    limit = time.monotonic() + seconds
    while not os.path.exists(path):
        if time.monotonic() > limit:
            raise AssertionError(f"{path} was not written within {seconds} seconds, so this test read nothing")
        time.sleep(0.05)


def group_left(pgid: int) -> tuple:
    """R283: what is left of a process group on Linux and macOS, with the pids: "none left", "some left", or "could not
    be read" (no ps, its failure, a line that is no process, or a list without this very process), which is never none.
    A process that ended and waits to be reaped is not left."""
    try:
        r = subprocess.run(["ps", "-A", "-o", "pid=,pgid=,stat="], capture_output=True, text=True, timeout=30, encoding="utf-8")
        rows = [(int(pid), int(group), stat) for pid, group, stat in (x.split() for x in r.stdout.splitlines())]
    except (OSError, ValueError, subprocess.SubprocessError):
        return "could not be read", []
    if r.returncode != 0 or (os.getpid(), os.getpgrp()) not in [x[:2] for x in rows]:
        return "could not be read", []
    left = [pid for pid, group, stat in rows if group == pgid and not stat.startswith("Z")]
    return ("some left" if left else "none left"), left


def why_not_passed(names) -> str:
    """R226: for each name that did not pass, what its own file's run said of it (empty where it failed nowhere)."""
    parts = [x for n in sorted(names) for x in FAILED_THERE.get(n, [])] + (NOT_COUNTED if names else [])
    return "".join(f"\n{x}" for x in parts)


OUTCOME_RUNNER = """
import contextlib, gc, json, os, sys, unittest, warnings
tests_dir, name, out = sys.argv[1:4]
sys.path.insert(0, tests_dir)
suite = unittest.TestLoader().discover(tests_dir, pattern=name, top_level_dir=tests_dir)
class Passed(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.passed = []
    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test._testMethodName)
res = Passed()
TAIL = 6000  # R226: one fixed count, from the end of each message
with open(os.devnull, "w", encoding="utf-8") as dn, contextlib.redirect_stdout(dn), contextlib.redirect_stderr(dn), \
        warnings.catch_warnings(record=True) as seen:  # R177: every file a test leaves open is named
    warnings.simplefilter("always", ResourceWarning)
    suite.run(res)
    gc.collect()
left_open = [str(w.message) for w in seen if issubclass(w.category, ResourceWarning)]
def who(t):  # a subtest's failure is its test's; an error outside any test keeps its own description
    case = getattr(t, "test_case", t)
    return getattr(case, "_testMethodName", None) or str(t)
failed = [[who(t), str(t), text[-TAIL:], TAIL] for t, text in res.failures + res.errors]  # R226
with open(out, "w", encoding="utf-8") as f:
    json.dump({"passed": res.passed, "skipped": [[t._testMethodName, w] for t, w in res.skipped],
               "run": res.testsRun, "left_open": left_open, "failed": failed}, f)
"""


NOT_RUN_HERE: list = []
SET_ASIDE: dict = {}  # R288: test name -> "file: reason", not run on this system by a mark that is right


def set_aside_here(test: str, why: str, rows: dict, now: tuple, system: str = "") -> bool:
    """R288: the readers set aside a test its mark keeps from running on this system, where G9.38's sorter finds the mark
    right: it waits for an open row, or its own row is not about this system. Any other skip stays missing, red."""
    return ci_job.sort(test, why, rows, now, system or windows_waits.system_here())[0] != "fault"


def note_skips(name: str, skipped, failed, rows: dict, now: tuple, system: str = "") -> None:
    """Each skip of a file's run is "not run here", never a pass. A test is set aside only where every skip of it is by a
    mark that is right and no part of it failed."""
    good, bad = {}, set(failed)
    for test, why in skipped:
        NOT_RUN_HERE.append(f"{name}: {test} ({why})")
        if set_aside_here(test, why, rows, now, system):
            good[test] = f"{name}: {why}"
        else:
            bad.add(test)
    SET_ASIDE.update({test: why for test, why in good.items() if test not in bad})


def aside_lines(aside: dict, rows, system: str = "") -> list:
    """R288: what the readers set aside on this system, each by name with its mark's reason, their count, and the rows
    whose test that is: those that promise something on this system, and those about another system alone."""
    system = system or windows_waits.system_here()
    if not aside:
        return []
    out = [f"set aside on {system} by its mark, {len(aside)} test(s); none of them counts as passed here"]
    for test in sorted(aside):
        where, why = aside[test].split(": ", 1)
        out.append(f"set aside on {system}: {where}: {test} ({why})")
    for lead, here in ((f"rows promised on {system} whose test does not run there: ", True),
                       (f"rows not about {system}, not checked by this run: ", False)):
        ids = [r["id"] for r in rows if r.get("test") in aside and (system in ci_job.systems_of(r)) is here]
        out += [lead + ", ".join(ids)] if ids else []
    return out


NOT_COUNTED: list = []  # R249: files none of whose tests counted, each with why
FILE_LIMIT = 4200 if os.name == "nt" else 1800  # R249: seconds one other test file may run in the gate before every process it
#   started is stopped. Windows: test_minions.py ran 2051 and 2118 s on a Windows 11 laptop, 1591 and 1601 s on a Windows 10 one
FAILED_THERE: dict = {}  # R226: test name -> what each other file's own run said of it when it failed or errored
LEFT_OPEN: list = []  # R177: the ResourceWarnings each other test file's own run raised


def defined_twice(path: str) -> list:
    """G9.6: test names a file defines more than once. A later twin hides the real body, and its name still passes."""
    seen = collections.Counter(n.name for n in ast.walk(ast.parse(fread(path)))
                               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test"))
    return sorted(k for k, c in seen.items() if c > 1)


_RAN = None


def others_ran() -> set:
    """The tests of every OTHER test file that ran to a pass, each file in its own process, run once per gate run."""
    global _RAN
    if _RAN is None:
        _RAN = names_that_ran()
    return _RAN


# R184: this file's own tests count from this run's own result, never from being collected. GateResult records each
# name the runner gives addSuccess; a skip (by mark or by skipTest() at run time), an expected failure, an error or a
# failure is not a success, so it is not a pass, the same outcome every other file's run is read for.
OWN_PASSED: set = set()
OWN_GIVEN: set = set()  # R184: every test of this file the run was given, set by GateRunner
FIRST_DONE = False  # set by GateSuite once every test of this file but the READERS has ended
READERS = frozenset({  # the checks that read which tests passed: they run after every other test of this file
    "test_PROMISES_no_version_ships_while_a_promise_due_in_it_is_not_built",
    "test_PROMISES_every_built_row_names_a_test_that_ran_at_any_version",
    "test_every_proof_named_in_the_plan_is_a_real_test_and_every_test_has_a_codon",
})


def ran_here() -> set:
    """Every test that ran to a pass: the other files' (each in its own process) and this file's own (OWN_PASSED)."""
    if not FIRST_DONE:
        raise AssertionError("this file's own tests count only once each has ended, from this run's own result "
                             "(R184): run the whole file, python tests/test_strand.py")
    return others_ran() | OWN_PASSED


class GateResult(unittest.TextTestResult):
    """R184: the gate's own result. Only a name given to addSuccess is a pass of this file."""

    def addSuccess(self, test):
        super().addSuccess(test)
        if type(test).__module__ == __name__:
            OWN_PASSED.add(test._testMethodName)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)  # R288: a part of this file's own that fails is red by this result itself
        case = getattr(test, "test_case", test)
        if type(case).__module__ == __name__:
            note_skips("test_strand.py", [[case._testMethodName, reason]], (), *ci_job.promises(ROOT))


class GateRunner(unittest.TextTestRunner):
    resultclass = GateResult

    def run(self, test):
        # R184: the names this run was given, read before it runs (a suite lets go of each test once it has run)
        todo = [test]
        while todo:
            x = todo.pop()
            if isinstance(x, unittest.TestSuite):
                todo.extend(x)
            else:
                OWN_GIVEN.add(getattr(x, "_testMethodName", ""))
        return super().run(test)


class GateSuite(unittest.TestSuite):
    """R184: every test of this file but the READERS first, then the READERS, which see what passed before them."""

    def __init__(self, tests=()):
        flat, todo = [], list(tests)
        while todo:
            x = todo.pop(0)
            if isinstance(x, unittest.TestSuite):
                todo[:0] = list(x)
            else:
                flat.append(x)
        first = [t for t in flat if getattr(t, "_testMethodName", "") not in READERS]
        self.first_count = len(first)
        super().__init__(first + [t for t in flat if getattr(t, "_testMethodName", "") in READERS])

    def __iter__(self):
        global FIRST_DONE
        for i, t in enumerate(list(self._tests)):
            if i == self.first_count:
                FIRST_DONE = True
            yield t
        FIRST_DONE = True


def load_tests(loader, tests, pattern):
    return GateSuite(tests)


def v(s):
    return tuple(int(x) for x in s.split("."))


# A filed row (G9.20): kept, due in no version while 'filed' holds text. The one question every check asks of it.
FILED_LEAD = re.compile(r"By the (maintainer|owner)'s word, (\d{4}-\d{2}-\d{2}): ")


def filed(r) -> bool:
    return bool(str(r.get("filed") or "").strip())


def due_not_built(rows, version, ran, plan, aside=()) -> list:
    """Rows due in this version or before with no test that ran and passed, or whose test the plan does not name.
    An unbuilt filed row is due in no version, whatever 'ship_in' says. A row whose test is set aside on this system
    (R288) is named by aside_lines instead."""
    out = []
    for r in rows:
        if (filed(r) and not r.get("test")) or r.get("test") in set(aside) - set(ran):
            continue
        if v(r["ship_in"]) <= version:
            if r.get("test") not in ran:
                out.append(f"{r['id']} ({r['promise'][:60]}...) is due in {r['ship_in']} and has no test that ran and "
                           "passed. Build it, or have its date moved (see how_to_use in PROMISES.json).")
            elif f"`{r['test']}`" not in plan:
                out.append(f"{r['id']}: its test is not named in the plan")
    return out


def built_not_passed(rows, ran, plan, aside=()) -> list:
    """A row marked built, filed or not, points at a test that ran and passed today and that the plan names. A row whose
    test is set aside on this system (R288) is named by aside_lines instead."""
    out = []
    for r in rows:
        if r.get("test") and r["test"] not in set(aside) - set(ran):
            if r["test"] not in ran:
                out.append(f"{r['id']}: its test {r['test']} was not collected or did not pass")
            elif f"`{r['test']}`" not in plan:
                out.append(f"{r['id']}: its test is not named in the plan")
    return out


def owed(r) -> str:
    """G9.2: what a row still owes a real machine, from its own field proof_owed; absent, empty or only
    spaces is nothing. Words in the proven line decide nothing."""
    o = r.get("proof_owed")
    return "" if o is None else str(o).strip()


def proven(r) -> bool:
    """G9.2: the ONE question every gate asks of a row: proven only with a proven line AND nothing owed."""
    return bool(str(r.get("proven") or "").strip()) and not owed(r)


def not_proven_after(rows, version) -> list:
    """Rows of an earlier version that are not proven (see proven()); the message names what is owed. A filed row is
    not asked while it is filed."""
    out = []
    for r in rows:
        if filed(r) or v(r["ship_in"]) >= version or proven(r):
            continue
        out.append(f"{r['id']} shipped in {r['ship_in']} and still owes a real machine: {owed(r)}" if owed(r) else
                   f"{r['id']} shipped in {r['ship_in']} and no real machine has proven it yet")
    return out


def filed_text_faults(rows) -> list:
    """A filed row's text opens with whose word and the day (the gate reads those first words only); a person's
    row is filed only by the owner's word."""
    out = []
    for r in rows:
        if not filed(r):
            continue
        m = FILED_LEAD.match(r["filed"])
        day = None
        if m:
            try:
                day = datetime.date.fromisoformat(m.group(2))
            except ValueError:
                day = None
        if not m or day is None:
            out.append(f"{r['id']}: 'filed' must begin \"By the maintainer's word, YYYY-MM-DD: \" or "
                       "\"By the owner's word, YYYY-MM-DD: \", a real day")
        elif r.get("owner") == "person" and m.group(1) != "owner":
            out.append(f"{r['id']}: a person's row is filed only by the owner's word")
    return out


class Promises(unittest.TestCase):
    """A lesson is a gate, not a note."""
    maxDiff = None  # a refusal names every row, not the first alone (seen 2026-12-24: 53 rows, one name in the log)

    def setUp(self):
        self.doc = jload(os.path.join(ROOT, "PROMISES.json"))
        self.rows = self.doc["rows"]
        self.version = version()
        self.plan = plan_text()

    def test_PROMISES_every_row_is_whole_and_its_codon_is_in_the_plan(self):
        ids = [r["id"] for r in self.rows]
        self.assertEqual(len(ids), len(set(ids)), "two rows share an id")
        for r in self.rows:
            for k in ("id", "seen", "promise", "codon", "owner", "first_ship_in", "ship_in"):
                self.assertTrue(r.get(k), f"{r.get('id')}: '{k}' is empty")
            self.assertIn(r["owner"], ("person", "maintainer"), r["id"])
            self.assertIn(f"| {r['codon']} |", self.plan, f"{r['id']}: codon {r['codon']} is not in the plan")

    def test_PROMISES_a_lesson_not_taken_is_written_down_with_its_reason(self):
        for d in self.doc.get("declined", []):
            self.assertTrue(d.get("heard") and d.get("why"), "a declined lesson needs what was heard and why it was not taken")

    def test_PROMISES_no_version_ships_while_a_promise_due_in_it_is_not_built(self):
        ran = ran_here()
        self.assertEqual(due_not_built(self.rows, self.version, ran, self.plan, SET_ASIDE), [],
                         why_not_passed({r.get("test") for r in self.rows} - ran))

    def test_PROMISES_every_built_row_names_a_test_that_ran_at_any_version(self):
        """A row marked built points at a test that ran and passed today, not only once its version is due."""
        ran = ran_here()
        self.assertEqual(built_not_passed(self.rows, ran, self.plan, SET_ASIDE), [],
                         why_not_passed({r.get("test") for r in self.rows} - ran))

    def test_PROMISES_the_version_after_needs_proof_on_a_real_machine(self):
        self.assertEqual(being_read_faults(BEING_READ), [])
        self.assertEqual(not_proven_faults(self.rows, self.version), [])

    def test_G9_2_a_row_that_still_owes_proof_is_not_proven(self):
        """Row R184. The file's own rows first: every row that owes is refused, read as a version after all of them, and
        the message carries what it owes. Then made rows, at 0.2.0."""
        after = max(v(r["ship_in"]) for r in self.rows)
        after = (after[0], after[1], after[2] + 1)
        owing = sorted(r["id"] for r in self.rows if owed(r) and not filed(r))
        refused = {x.split()[0]: x for x in not_proven_after(self.rows, after)}
        self.assertEqual([i for i in owing if i not in refused], [], "rows that owe and were counted proven")
        for r in self.rows:
            if r["id"] in owing:
                self.assertIn(owed(r), refused[r["id"]], r["id"])
        base = dict(promise="p", test="t", ship_in="0.1.0", first_ship_in="0.1.0", filed="")
        made = (("owed with a proven line", dict(base, id="O1", proven="seen on a machine", proof_owed="the Mac half"),
                 ["O1 shipped in 0.1.0 and still owes a real machine: the Mac half"]),
                ("owed with no proven line", dict(base, id="O2", proven="", proof_owed="all of it"),
                 ["O2 shipped in 0.1.0 and still owes a real machine: all of it"]),
                ("no field, words in the line", dict(base, id="O3", proven="seen; not proven yet: the Mac half"), []),
                ("an empty field", dict(base, id="O4", proven="seen", proof_owed=""), []),
                ("a field of spaces", dict(base, id="O5", proven="seen", proof_owed="  \t "), []),
                ("ships in the version itself", dict(base, id="O6", ship_in="0.2.0", proven="", proof_owed="x"), []),
                ("no proven line, no field", dict(base, id="O7", proven=""),
                 ["O7 shipped in 0.1.0 and no real machine has proven it yet"]))
        for name, row, want in made:
            with self.subTest(name):
                self.assertEqual(not_proven_after([row], v("0.2.0")), want)
                self.assertEqual(proven(row), name in ("no field, words in the line", "an empty field",
                                                       "a field of spaces"))

    def test_G9_22_the_gates_read_their_version_or_fail(self):
        """Row R227. The gates judge by the tool's own version line, and a version that is not there, cannot be read or
        reads 0.0.0 fails them; the two kinds of row they refuse are seen refused at the version read."""
        good = fread(os.path.join(ROOT, "scripts", "minions.py"))
        v_now = version()
        self.assertGreater(v_now, (0, 0, 0))
        self.assertEqual(version_of(good), v_now)
        for name, text in (("no version line", re.sub(r'(?m)^VERSION = .*\n', "", good)),
                           ("0.0.0", re.sub(r'(?m)^VERSION = .*$', 'VERSION = "0.0.0"', good)),
                           ("two lines", good + '\nVERSION = "9.9.9"\n'),
                           ("a line that is not the version's", re.sub(r'(?m)^VERSION = .*$', 'VERSION = "X"', good)),
                           ("an empty file", "")):
            with self.subTest(name), self.assertRaises(AssertionError):
                version_of(text)
        base = tempfile.mkdtemp()
        try:
            with self.subTest("no file"), self.assertRaisesRegex(AssertionError, "could not read"):
                version(base)
            os.makedirs(os.path.join(base, "scripts"))
            with open(os.path.join(base, "scripts", "minions.py"), "wb") as f:
                f.write(b'VERSION = "\xff\xfe"\n')
            with self.subTest("not text"), self.assertRaises(AssertionError):
                version(base)
            os.remove(os.path.join(base, "scripts", "minions.py"))
            os.mkdir(os.path.join(base, "scripts", "minions.py"))
            with self.subTest("a folder in its place"), self.assertRaisesRegex(AssertionError, "could not read"):
                version(base)
            os.rmdir(os.path.join(base, "scripts", "minions.py"))
            with open(os.path.join(base, "scripts", "minions.py"), "w", encoding="utf-8") as f:
                f.write(good)
            self.assertEqual(version(base), v_now)
            os.mkdir(os.path.join(base, ".claude-plugin"))
            own = ".".join(map(str, v_now))
            for name, text, fails in (("the same version", json.dumps({"version": own}), ""),
                                      ("another version", json.dumps({"version": own + "1"}), "names version"),
                                      ("no version", "{}", "could not be read"), ("not json", "{", "could not be read"),
                                      ("a list", "[]", "could not be read")):
                with open(os.path.join(base, ".claude-plugin", "plugin.json"), "w", encoding="utf-8") as f:
                    f.write(text)
                with self.subTest("the plugin manifest: " + name):
                    if fails:
                        with self.assertRaisesRegex(AssertionError, fails):
                            version(base)
                    else:
                        self.assertEqual(version(base), v_now)
        finally:
            shutil.rmtree(base)
        # the two kinds of row, planted at the version read: one due and not built, one that shipped before and is unproven
        plan = ""
        due = dict(id="X1", promise="p", test="", ship_in=".".join(map(str, v_now)), proven="")
        self.assertEqual(len(due_not_built([due], v_now, set(), plan)), 1)
        before = dict(id="X2", promise="p", test="t", ship_in="0.0.9", proven="")
        self.assertEqual([x.split()[0] for x in not_proven_after([before], v_now)], ["X2"])
        with self.subTest("the list of rows being read: only its own version, only its own ids"):
            ids = {"R1", "R2", "R3"}  # made up: the real list may shrink to nothing
            rows = [dict(id=i, promise="p", test="t", ship_in="0.1.0", proven="") for i in sorted(ids)]
            self.assertEqual(not_proven_faults(rows, (0, 1, 1), ids), [])
            for ver in ((0, 1, 2), (0, 1, 10), (0, 1, 11), (0, 2, 0), (0, 2, 1), (1, 1, 1)):
                self.assertEqual(len(not_proven_faults(rows, ver, ids)), 3, ver)
            stranger = dict(id="X3", promise="p", test="t", ship_in="0.1.0", proven="")
            self.assertEqual([x.split()[0] for x in not_proven_faults(rows + [stranger], (0, 1, 1), ids)], ["X3"])
            proven = [dict(rows[0], proven="seen on a machine")] + rows[1:]
            filed = [dict(rows[0], filed="By the maintainer's word, 2026-12-01: waits for a real report.")] + rows[1:]
            for name, changed in (("proven", proven), ("filed", filed), ("gone", rows[1:])):
                self.assertEqual([x.split(":")[0] for x in not_proven_faults(changed, (0, 1, 1), ids)], ["R1"], name)
        with self.subTest("the list only shrinks"):
            self.assertEqual(being_read_faults({"R129", "R210"}), [])
            self.assertEqual([x.split(":")[0] for x in being_read_faults({"R129", "R161"})], ["R161"])
            self.assertTrue(being_read_faults([f"R{i}" for i in range(129, 158)])[-1].startswith("the list of rows being read holds 29"))

    def test_G9_20_a_filed_row_says_whose_word_and_the_day(self):
        """The file's own rows: every filed text opens with whose word and the day."""
        self.assertEqual(filed_text_faults(self.rows), [])

    def test_G9_20_the_gate_asks_a_filed_row_one_question(self):
        """Planted rows, each case refused first and the same row filed then passes where it should."""
        plan = "`test_built_one`"
        lead = "By the maintainer's word, 2026-11-27: waits for a real report. A what-if from reading."

        def row(**k):
            r = {"id": "R9", "promise": "a promise", "owner": "maintainer", "ship_in": "0.1.1", "first_ship_in": "0.1.1"}
            r.update(k)
            return r
        with self.subTest("1. a filed text without its opening or its date fails"):
            for bad in ("waits for a real report. A what-if.", "By the maintainer's word: waits for a real report. x",
                        "By the maintainer's word, 2026-13-40: waits for a real report. x",
                        "By someone's word, 2026-11-27: waits for a real report. x",
                        "by the maintainer's word, 2026-11-27: waits for a real report. x"):
                self.assertEqual(len(filed_text_faults([row(filed=bad)])), 1, bad)
            self.assertEqual(filed_text_faults([row(filed=lead)]), [])
        with self.subTest("2. a person's row filed by the maintainer's word fails"):
            self.assertEqual(len(filed_text_faults([row(owner="person", filed=lead)])), 1)
            self.assertEqual(filed_text_faults([row(owner="person", filed=lead.replace("maintainer's", "owner's"))]), [])
        with self.subTest("3. an unbuilt row due in the version under test fails; the same row filed passes"):
            self.assertEqual(len(due_not_built([row()], v("0.1.1"), set(), plan)), 1)
            self.assertEqual(len(due_not_built([row(filed="   ")], v("0.1.1"), set(), plan)), 1)
            self.assertEqual(due_not_built([row(filed=lead)], v("0.1.1"), set(), plan), [])
            self.assertEqual(due_not_built([row(filed=lead)], v("0.2.0"), set(), plan), [])
        with self.subTest("4. a built filed row whose test did not pass fails"):
            built = row(filed=lead, test="test_built_one")
            self.assertEqual(len(built_not_passed([built], set(), plan)), 1)              # missing
            self.assertEqual(len(due_not_built([built], v("0.1.1"), set(), plan)), 1)
            self.assertEqual(built_not_passed([built], {"test_built_one"}, plan), [])
            probe = ("import unittest\n\nclass T(unittest.TestCase):\n"
                     "    @unittest.skip('a planted skip')\n    def test_built_one(self):\n        pass\n\n"
                     "    def test_built_two(self):\n        self.fail('the real body')\n\n"
                     "    def test_built_two(self):\n        pass\n")
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "test_probe.py"), "w", encoding="utf-8") as f:
                    f.write(probe)
                before = len(NOT_RUN_HERE)
                ran = names_that_ran(d)
                twice = defined_twice(os.path.join(d, "test_probe.py"))
                del NOT_RUN_HERE[before:]
            self.assertEqual(len(built_not_passed([built], ran, plan)), 1)                # skipped
            self.assertEqual(twice, ["test_built_two"])                                     # named twice
        with self.subTest("5. a built row with no proven line where one is asked fails; the same row filed passes"):
            old = row(test="test_built_one", ship_in="0.1.0", first_ship_in="0.1.0")
            self.assertEqual(len(not_proven_after([old], v("0.1.1"))), 1)
            self.assertEqual(not_proven_after([dict(old, filed=lead)], v("0.1.1")), [])
            self.assertEqual(not_proven_after([dict(old, filed=lead)], v("0.2.0")), [])

    def test_PROMISES_a_date_moves_only_with_a_reason_and_a_persons_row_only_by_their_word(self):
        for r in self.rows:
            if r["ship_in"] != r["first_ship_in"]:
                self.assertTrue(r.get("moved_why"), f"{r['id']}: its date moved with no reason written")
                if r["owner"] == "person":
                    self.assertTrue(r.get("moved_by_person"), f"{r['id']}: only the person who saw it can move its date")


class Strand(unittest.TestCase):
    def test_every_proof_named_in_the_plan_is_a_real_test_and_every_test_has_a_codon(self):
        plan = plan_text()
        named = set(re.findall(r"`(test_[A-Za-z0-9_]+)`", plan))
        real = {t for t in all_test_names() if re.match(r"test_(?:G|INV)[0-9]", t)}
        missing = named - ran_here() - set(SET_ASIDE)
        self.assertEqual(missing, set(), "the plan names tests that were not collected or did not pass"
                         + why_not_passed(missing))
        # R341: a test written first, red until its cure, stands in the plan as planned; once it passes it must be named
        planned = set(re.findall(r"planned: (test_[A-Za-z0-9_]+)", plan)) - ran_here()
        self.assertEqual(real - named - planned, set(), "tests with no codon in the plan")
        self.assertEqual(ran_here() - all_test_names(), set(), "tests that ran and were not read")

    def test_G9_35_each_test_says_on_windows_what_it_holds_there(self):
        # R288: the readers set aside a test its own mark keeps from running here, where that mark is right by G9.38's sorter:
        # it waits for an open row, or its row is not about this system. Each is printed by name with its reason, with
        # their count and the rows not checked here. A bare skip, a wrong mark, or a test that also failed stays red.
        rows = {r["id"]: r for r in (
            {"id": "R1", "codon": "G1.1", "ship_in": "0.1.0", "test": "test_p", "promise": "A thing holds."},
            {"id": "R2", "codon": "G1.2", "ship_in": "0.1.0", "test": "test_a", "promise": "On Linux and Windows, a thing holds."},
            {"id": "R3", "codon": "G1.3", "ship_in": "0.1.0", "test": "test_b", "promise": "A thing holds."},
            {"id": "R4", "codon": "G1.4", "ship_in": "0.1.0", "test": "test_w", "promise": "On Windows, a thing holds."},
            {"id": "R9", "codon": "G1.9", "ship_in": "0.2.0", "test": "", "promise": "On Windows, a later thing holds."})}
        now, waits, shell = v("0.1.0"), "not on Windows until 0.2.0: row R9", "not for Windows: the hook written for a shell"
        only = f"not for Linux: {windows_waits.ONLY}a refusal of its own"
        for test, why, system, kept in (
                ("test_a", waits, "Windows", True), ("test_b", shell, "Windows", True), ("test_w", only, "Linux", True),
                ("test_a", waits, "Linux", False), ("test_b", shell, "Linux", False), ("test_w", only, "Windows", False),
                ("test_a", waits.replace("R9", "R1"), "Windows", False),  # a row that is built
                ("test_a", waits.replace("R9", "R8"), "Windows", False),  # no such row
                ("test_a", shell, "Windows", False), ("test_w", shell, "Windows", False),  # its own row names Windows
                ("test_b", "", "Windows", False), ("test_b", "no", "Windows", False),
                ("test_b", "not for Windows: ", "Windows", False), ("test_b", "only where git is installed", "Windows", False)):
            with self.subTest(test=test, why=why, system=system):
                self.assertIs(set_aside_here(test, why, rows, now, system), kept)
        kept_lines, kept_aside = list(NOT_RUN_HERE), dict(SET_ASIDE)
        self.addCleanup(lambda: (SET_ASIDE.clear(), SET_ASIDE.update(kept_aside)))
        self.addCleanup(lambda: NOT_RUN_HERE.__setitem__(slice(None), kept_lines))
        NOT_RUN_HERE.clear(); SET_ASIDE.clear()
        # one skipped in a part of it and failed in another is a failure, not set aside
        note_skips("test_x.py", [["test_a", waits], ["test_b", "no"], ["test_b", shell]], {"test_b"}, rows, now, "Windows")
        self.assertEqual(NOT_RUN_HERE, [f"test_x.py: test_a ({waits})", "test_x.py: test_b (no)", f"test_x.py: test_b ({shell})"])
        self.assertEqual(SET_ASIDE, {"test_a": f"test_x.py: {waits}"})
        with self.subTest("a good mark in one part, a bare skip in another"):
            SET_ASIDE.clear()
            note_skips("test_x.py", [["test_b", shell], ["test_b", "no"]], set(), rows, now, "Windows")
            self.assertEqual(SET_ASIDE, {})
        plan, all_rows = "`test_p` `test_a` `test_b` `test_w`", list(rows.values())
        aside = {"test_a": f"test_x.py: {waits}", "test_p": "test_x.py: passed all the same"}
        for ask in (lambda *more: due_not_built(all_rows, now, {"test_p"}, plan, *more),
                    lambda *more: built_not_passed(all_rows, {"test_p"}, plan, *more)):
            self.assertEqual([x[:2] for x in ask()], ["R2", "R3", "R4"])  # nothing is set aside unless it is given
            self.assertEqual([x[:2] for x in ask(aside)], ["R3", "R4"])
        self.assertEqual(aside_lines({"test_a": f"test_x.py: {waits}"}, all_rows, "Windows"), [
            "set aside on Windows by its mark, 1 test(s); none of them counts as passed here",
            f"set aside on Windows: test_x.py: test_a ({waits})",
            "rows promised on Windows whose test does not run there: R2"])
        self.assertEqual(aside_lines({"test_w": f"test_x.py: {only}"}, all_rows, "Linux"), [
            "set aside on Linux by its mark, 1 test(s); none of them counts as passed here",
            f"set aside on Linux: test_x.py: test_w ({only})",
            "rows not about Linux, not checked by this run: R4"])
        self.assertEqual(aside_lines({}, all_rows, "Windows"), [])
        # this file's own tests too: a skip reaches the same note through the gate's own result
        class OwnMarked(unittest.TestCase):
            @unittest.skip(f"not for {windows_waits.system_here()}: a planted mark")
            def test_G9_16_own_probe_marked(self):  # the codon of a row that names no system but Linux
                pass
        import io
        NOT_RUN_HERE.clear(); SET_ASIDE.clear()
        res = GateResult(unittest.runner._WritelnDecorator(io.StringIO()), False, 0)
        unittest.defaultTestLoader.loadTestsFromTestCase(OwnMarked).run(res)
        self.assertEqual(NOT_RUN_HERE, [f"test_strand.py: test_G9_16_own_probe_marked (not for {windows_waits.system_here()}: a planted mark)"])
        self.assertEqual(sorted(SET_ASIDE), [] if windows_waits.system_here() == "Linux" else ["test_G9_16_own_probe_marked"])
        # what the gate says at its end: the same lines, before its own line, which stays the last
        row = next(r for r in jload(os.path.join(ROOT, "PROMISES.json"))["rows"] if r.get("test"))
        NOT_RUN_HERE.clear(); SET_ASIDE.clear()
        SET_ASIDE[row["test"]] = f"test_x.py: {waits}"
        said = io.StringIO()
        with contextlib.redirect_stderr(said), contextlib.redirect_stdout(said):
            say_the_end(True, 1, "here")
        said = said.getvalue().splitlines()
        self.assertEqual(said[1:2] + said[-1:], [f"not run here: set aside on {windows_waits.system_here()}: test_x.py: {row['test']} ({waits})",
                                                 "gate: passed: 1 test(s) of the gate, here"])
        self.assertTrue(any(x.startswith("not run here: rows ") and row["id"] in x for x in said), said)
        # none of the row's 26 tests still waits for this row
        marked = [f"{n}: {t}" for n in sorted(os.listdir(TESTS)) if n.startswith("test_") and n.endswith(".py")
                  for t, r in windows_marks(fread(os.path.join(TESTS, n)))[0] if r == "R288"]
        self.assertEqual(marked, [], "tests that still wait for row R288")

    def test_G9_6_the_gate_counts_only_tests_that_ran(self):
        """The gate's self-test: it plants every way a test can look present and not run, and must refuse each.
        Not counted: a test after a helper's return, one renamed out of collection, one under `if False:`, one
        marked skipped (listed as not run here), one that fails, one whose text sits in a string. A test shadowed by
        a later twin of the same name is counted by name, so the twice-defined check refuses it instead.
        R184: this file's own tests count only from GateResult: a skip by mark, a skipTest() at run time and an
        expected failure are not passes; the plain pass is."""
        class OwnProbe(unittest.TestCase):
            def test_own_probe_passes(self):
                pass

            @unittest.skip("a planted skip by mark")
            def test_own_probe_marked(self):
                pass

            def test_own_probe_skips_itself(self):
                self.skipTest("a planted skipTest at run time")

            @unittest.expectedFailure
            def test_own_probe_expected(self):
                self.fail("a planted expected failure")
        names = {"test_own_probe_passes", "test_own_probe_marked", "test_own_probe_skips_itself",
                 "test_own_probe_expected"}
        import io
        try:
            res = GateResult(unittest.runner._WritelnDecorator(io.StringIO()), False, 0)
            unittest.defaultTestLoader.loadTestsFromTestCase(OwnProbe).run(res)
            self.assertEqual((res.testsRun, len(res.skipped), len(res.expectedFailures)), (4, 2, 1))
            self.assertEqual(OWN_PASSED & names, {"test_own_probe_passes"})
        finally:
            OWN_PASSED.difference_update(names)
        probe = (
            "import unittest\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_probe_reached(self):\n"
            "        self.assertTrue(True)\n\n"
            "    def helper(self):\n"
            "        return\n\n"
            "        def test_probe_after_a_return(self):\n"
            "            pass\n\n"
            "    def xtest_probe_renamed(self):\n"
            "        pass\n\n"
            "    if False:\n"
            "        def test_probe_under_if_false(self):\n"
            "            pass\n\n"
            "    @unittest.skip('a planted skip')\n"
            "    def test_probe_skipped(self):\n"
            "        pass\n\n"
            f"    @unittest.skip('not for {windows_waits.system_here()}: only on Windows: a planted one')\n"
            "    def test_probe_windows_only(self):\n"
            "        pass\n\n"
            "    @unittest.skip('Windows only: other words')\n"
            "    def test_probe_windows_other_words(self):\n"
            "        pass\n\n"
            "    def test_probe_fails(self):\n"
            "        self.fail('no')\n\n"
            "    def test_probe_shadowed(self):\n"
            "        self.fail('the real body')\n\n"
            "    def test_probe_shadowed(self):\n"
            "        pass\n\n"
            "_OLD = '''\n"
            "    def test_probe_in_a_string(self):\n"
            "        pass\n"
            "'''\n")
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "test_probe.py"), "w", encoding="utf-8") as f:
                f.write(probe)
            before, aside = len(NOT_RUN_HERE), set(SET_ASIDE)
            ran = names_that_ran(d)
            twice = defined_twice(os.path.join(d, "test_probe.py"))
        self.assertEqual(ran, {"test_probe_reached", "test_probe_shadowed"})
        self.assertEqual(twice, ["test_probe_shadowed"])
        self.assertTrue(any("test_probe_skipped (a planted skip)" in x for x in NOT_RUN_HERE[before:]), NOT_RUN_HERE)
        # a Windows-only skip on a test no row names is "not run here" and nothing more: it is not set aside (R288)
        self.assertTrue(any(f"test_probe_windows_only (not for {windows_waits.system_here()}: only on Windows: a planted one)" in x for x in NOT_RUN_HERE[before:]))
        self.assertEqual(set(SET_ASIDE) - aside, set())
        del NOT_RUN_HERE[before:]

    def test_G9_6_b_why_a_test_did_not_pass_reaches_the_gates_message(self):
        """R226 (seen once, 2026-11-28, in this repository's own CI on one of four Python versions): in the gate's run
        of another test file a test did not pass that had passed minutes before in the same job, and the gate's
        failure named it with nothing of why. Each file's own run now writes every test that failed or errored with
        the last part of its message, a fixed count it names, and the gate's failure prints them under the names."""
        words = "the planted reason " + "x" * 7000 + " its very last words"
        probe = ("import unittest\n\nclass T(unittest.TestCase):\n"
                 "    def test_probe_fails_with_words(self):\n"
                 f"        self.fail({words!r})\n\n"
                 "    def test_probe_errors(self):\n"
                 "        raise RuntimeError('a planted error')\n\n"
                 "    def test_probe_sub(self):\n"
                 "        with self.subTest('one part'):\n"
                 "            self.assertEqual(1, 2, 'a planted subtest')\n\n"
                 "    def test_probe_passes(self):\n"
                 "        pass\n")
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "test_probe.py"), "w", encoding="utf-8") as f:
                f.write(probe)
            ran = names_that_ran(d)
        planted = {"test_probe_fails_with_words", "test_probe_errors", "test_probe_sub"}
        try:
            self.assertEqual(ran, {"test_probe_passes"})  # what counts as passed is untouched
            with self.assertRaises(AssertionError) as caught:
                self.assertEqual(planted - ran, set(), "the plan names tests that were not collected or did not pass"
                                 + why_not_passed(planted - ran))
            said = str(caught.exception)
            for name in planted:
                # Python 3.10 names a test "NAME (test_probe.T)", 3.11 and later "NAME (test_probe.T.NAME)"
                self.assertRegex(said, rf"\ntest_probe\.py: {name} \(test_probe\.T(\.{name})?\)( \[one part\])? did not "
                                       r"pass; the last 6000 characters of its message:\n")
            self.assertIn("its very last words", said)
            self.assertNotIn("the planted reason", said)  # cut at the fixed count, and the line says so
            self.assertIn("RuntimeError: a planted error", said)
            self.assertIn("AssertionError: 1 != 2 : a planted subtest", said)
            self.assertEqual(why_not_passed({"test_probe_passes", "test_no_such"}), "")
        finally:
            for name in planted:
                FAILED_THERE.pop(name, None)

    def test_G9_15_the_tests_close_every_file_they_open(self):
        """R177: a full run printed 24 ResourceWarning lines (files the tests opened and left to the collector). Each
        other test file's own run records them (warnings always shown, a collection at its end), and the gate fails
        on any. A planted probe that leaves a file open is named; the same probe closing it is not."""
        others_ran()
        self.assertEqual(LEFT_OPEN, [], "files a test left open (R177)")
        leaky = ("import os, unittest\n\n"
                 "class T(unittest.TestCase):\n"
                 "    def test_probe_leaves_it_open(self):\n"
                 "        self.assertTrue(open(os.devnull, encoding='utf-8').read() == '')\n")
        closed = leaky.replace("open(os.devnull, encoding='utf-8').read() == ''", "True")
        for text, want in ((leaky, 1), (closed, 0)):
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "test_probe.py"), "w", encoding="utf-8") as f:
                    f.write(text)
                before = len(LEFT_OPEN)
                self.assertEqual(names_that_ran(d), {"test_probe_leaves_it_open"})
                got = LEFT_OPEN[before:]
                del LEFT_OPEN[before:]
            self.assertEqual(len(got), want, got)
            if want:
                self.assertIn("test_probe.py: unclosed file", got[0])

    def test_G9_30_a_test_that_fails_part_way_leaves_nothing_open(self):
        # R270 (2026-12-10, a Mac): four lock tests stopped on an assert before they ended their child, and a socket's
        # bind raised before its close, so G9_15 named what they left. Here a real test of each such kind is stopped
        # part-way on purpose, in the gate's own run of a file, with its child or its socket open, and nothing is left.
        planted = """
import os, subprocess, sys, types, unittest, weakref
from unittest import mock
sys.path.insert(0, {tests!r})
import test_minions as T

BEGUN = weakref.WeakSet()
class Child(subprocess.Popen):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        BEGUN.add(self)

def stop(*args, **kw):
    n = sum(1 for p in BEGUN if p.stdout is not None and not p.stdout.closed)
    raise AssertionError(f"stopped part-way on purpose, {{n}} children open")

class Socket(T.socket.socket):
    def bind(self, path):
        raise OSError("AF_UNIX path too long (stopped part-way on purpose, 1 socket open)")

def like(module, **other):
    return types.SimpleNamespace(**dict(vars(module), **other))

def load_tests(loader, tests, pattern):
    case = {case}
    test = getattr(case, case._testMethodName)
    if getattr(test, "__unittest_skip__", False):  # its own mark keeps it from this system: the outer test says so
        with open({said!r}, "w", encoding="utf-8") as f:
            f.write(test.__unittest_skip_why__)
    for what, name, other in {patches}:  # this process runs this one test and ends
        mock.patch.object(what, name, other).start()
    return unittest.TestSuite([case])
"""
        kinds = (
            ("G6Lock", "test_G6_36_two_real_processes_lose_nothing_and_leave_the_record_and_its_copy_whole",
             '[(T.subprocess, "Popen", Child), (T, "lock_result", stop)]', "2 children open"),
            ("P1a", "test_G5_15_the_job_hook_refuses_a_job_without_a_fresh_private_read",
             '[(T.subprocess, "Popen", Child), (T, "time", like(T.time, sleep=stop))]', "1 children open"),
            ("G6Lock", "test_G6_36_the_socket_an_older_version_left_for_its_pass_is_taken_away",
             '[(T, "socket", like(T.socket, socket=Socket))]', "1 socket open"))
        for case, name, patches, held in kinds:
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                said = os.path.join(d, "not-run-here.txt")
                with open(os.path.join(d, "test_probe.py"), "w", encoding="utf-8") as f:
                    f.write(planted.format(tests=TESTS, case=f"T.{case}({name!r})", patches=patches, said=said))
                before, kept = len(LEFT_OPEN), FAILED_THERE.pop(name, None)
                ran = names_that_ran(d)
                left, failed = LEFT_OPEN[before:], FAILED_THERE.pop(name, [])
                del LEFT_OPEN[before:]
                if kept is not None:
                    FAILED_THERE[name] = kept
                self.assertEqual(ran, set())
                if os.path.exists(said):  # on Windows the hook for a shell and a socket of a path are not there to stop
                    self.assertEqual((failed, left), ([], []))
                    self.skipTest(f"not for {windows_waits.system_here()}: {name} is not run there: {fread(said)}")
                self.assertTrue(any(f"stopped part-way on purpose, {held}" in x for x in failed), failed)
                self.assertEqual(left, [], "left open by a test that failed part-way")
        # every child of that file starts by the one road that ends it, and every socket is opened in a with
        tree = ast.parse(fread(os.path.join(TESTS, "test_minions.py")))
        inside = {id(x) for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "started"
                  for x in ast.walk(n)}
        inside |= {id(i.context_expr) for n in ast.walk(tree) if isinstance(n, ast.With) for i in n.items}
        opened = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and ast.unparse(n.func) in ("subprocess.Popen", "socket.socket")]
        self.assertGreater(len(opened), 0)
        self.assertEqual([n.lineno for n in opened if id(n) not in inside], [], "opened with no cleanup")

    def test_G9_26_the_gates_limit_stops_every_process_a_test_file_started(self):
        # R249 (2026-12-05): at its limit the gate stopped a test file's own process only, so a process that file had
        # started ran on; and on Windows the gate then waited, with no limit, on output pipes such a process holds
        # open (read in Python's subprocess.py). Each file now starts at the head of a group of its own (a new session
        # on Linux and macOS, a Job Object on Windows) and writes to a file, never a pipe. At the limit the whole group
        # is stopped, the file is named, and the gate returns within the limit and a margin. Where no group can be
        # made, none of that file's tests counts as passed, and the gate says why.
        me = sys.modules[__name__]
        limit, margin = 5, 30
        with tempfile.TemporaryDirectory() as d:
            tests = os.path.join(d, "tests")
            os.mkdir(tests)
            pid_file = os.path.join(d, "planted.pid")
            planted = os.path.join(d, "planted.py")
            with open(planted, "w", encoding="utf-8") as f:
                f.write("import os, sys, time\n"
                        "with open(sys.argv[1], 'w', encoding='utf-8') as f:\n"
                        "    f.write(str(os.getpid()))\n"
                        "time.sleep(300)\n")
            with open(os.path.join(tests, "test_probe.py"), "w", encoding="utf-8") as f:
                # the process it starts holds the gate's own output channel (fds 1 and 2), as a pipe or a file
                f.write("import subprocess, sys, time, unittest\n\n"
                        "class T(unittest.TestCase):\n"
                        "    def test_probe_hangs(self):\n"
                        f"        subprocess.Popen([sys.executable, {planted!r}, {pid_file!r}], stdout=1, stderr=2)\n"
                        "        time.sleep(300)\n")
            start = time.monotonic()
            try:
                with mock.patch.object(me, "FILE_LIMIT", limit):
                    names_that_ran(tests)
                said = "(the gate returned with no word of its limit)"
            except Exception as e:  # noqa: BLE001  what the gate said, whatever its kind, is read below
                said = f"{type(e).__name__}: {e}"
            took = time.monotonic() - start
            pid = int(fread(pid_file)) if os.path.exists(pid_file) else None
            # held from here on: by its own script's name, or on Windows by the program that runs it
            held = Held(pid, sys.executable if os.name == "nt" else planted) if pid else None
            try:
                deadline = time.monotonic() + 15
                while pid and still_running(pid) and time.monotonic() < deadline:
                    time.sleep(0.2)
                left = bool(pid) and still_running(pid)
            finally:
                if held is not None:
                    held.end()
        self.assertIsNotNone(pid, "the planted process never started, so this test read nothing")
        self.assertFalse(left, "a process the test file started was still running after the gate's limit")
        self.assertLess(took, limit + margin, f"the gate took {took:.0f} seconds to return from a {limit}-second limit")
        self.assertIn(f"test_probe.py ran over the gate's limit of {limit} seconds and was stopped, with every process "
                      "it started (R249): nothing of it counts", said)
        # seen 2026-12-12: a process that ends between the open of its /proc file and the read of it is not running
        # (the read raises ProcessLookupError); here that moment is made on purpose
        if os.path.isdir("/proc/self"):
            child, real_open, opened = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]), open, []

            def ends_after_the_open(path, *a, **k):
                f = real_open(path, *a, **k)
                child.kill()
                child.wait()
                opened.append(path)
                return f
            try:
                self.assertTrue(still_running(child.pid))
                with mock.patch.object(me, "open", ends_after_the_open, create=True):
                    self.assertFalse(still_running(child.pid))
                self.assertEqual(opened, [f"/proc/{child.pid}/stat"])
            finally:
                child.kill()
                child.wait()
        # where no group can be made, that file's tests are not counted, and the gate says why
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "test_probe.py"), "w", encoding="utf-8") as f:
                f.write("import unittest\n\nclass T(unittest.TestCase):\n    def test_probe_passes(self):\n        pass\n")

            def refused(*a, **k):
                raise GroupNotMade("a planted refusal")
            before = len(NOT_COUNTED)
            with mock.patch.object(me, "OwnGroup", refused):
                ran = names_that_ran(d)
        try:
            self.assertEqual(ran, set())
            line = ("test_probe.py: the gate could not start it at the head of a group of its own here (a planted "
                    "refusal), so none of its tests counts as passed (R249)")
            self.assertEqual(NOT_COUNTED[before:], [line])
            self.assertIn(line, why_not_passed({"test_probe_passes"}))
        finally:
            del NOT_COUNTED[before:]

    def test_G9_33_every_text_a_test_opens_names_its_encoding(self):
        # Row R285, seen in CI 2026-12-12: 6 tests read the tool's own file with no encoding named, and Python on
        # Windows read it in the computer's code page. Every text of the test files is opened as UTF-8 by name.
        for planted, want in (
                ("o~pen('x')", 1), ("o~pen('x', 'w')", 1), ("o~pen('x', mode='a')", 1), ("io.o~pen('x')", 1),
                ("os.f~dopen(3, 'w')", 1),
                ("p.o~pen()", 1), ("pathlib.Path(x).o~pen('w')", 1), ("p.r~ead_text()", 1), ("p.w~rite_text('x')", 1),
                ("tempfile.N~amedTemporaryFile('w')", 1),
                ("subprocess.r~un(a, text=True)", 1), ("subprocess.P~open(a, universal_newlines=True)", 1),
                ("o~pen('x', encoding='cp1252')", 1), ("o~pen('x', encoding=None)", 1), ("run = \"o~pen('x').read()\"", 1),
                ("o~pen('x', 'rb')", 0), ("o~pen('x', 'wb' if a else 'ab')", 0), ("o~pen('x', encoding='utf-8')", 0),
                ("os.o~pen('x', os.O_RDONLY)", 0), ("tarfile.o~pen('x')", 0), ("p.o~pen('rb')", 0),
                ("tempfile.N~amedTemporaryFile()", 0),
                ("subprocess.r~un(a, capture_output=True)", 0), ("subprocess.r~un(a, text=True, encoding='utf-8')", 0),
                ("run = \"o~pen('x', encoding='utf-8').read()\"", 0), ("say = 'the words o~pen(x stay words'", 0)):
            planted = planted.replace("~", "")  # so this file's own planted lines are not read as programs held here
            with self.subTest(planted=planted):
                self.assertEqual(len(texts_without_utf8(planted)), want, texts_without_utf8(planted))
        # hold_check.py is the family's, held byte for byte by G5.33's test: its form is not this project's to change
        files = sorted(n for n in os.listdir(os.path.join(ROOT, "tests")) if n.endswith(".py") and n != "hold_check.py")
        self.assertIn("test_minions.py", files)
        for name in files:
            with self.subTest(file=name):
                with open(os.path.join(ROOT, "tests", name), encoding="utf-8") as f:
                    self.assertEqual(texts_without_utf8(f.read()), [])

    @not_for("Windows", "it starts a test file in a Job Object, not a new session (G9.26)")
    def test_G9_31_a_system_that_refuses_the_new_session_is_said_and_its_file_never_counts(self):
        # R282 (2026-12-12): G9.26's refusal is planted above OwnGroup, so it could not see that on Linux and macOS a
        # refused new session left OwnGroup as a bare PermissionError. Here the start itself is refused, so OwnGroup's
        # own code runs: the gate says why in its own words, none of the file's tests counts, and the next file runs.
        start = subprocess.Popen
        for refusal in (PermissionError(1, "Operation not permitted"), BlockingIOError(11, "a planted refusal")):
            asked = []

            def refused(argv, *a, **k):
                if k.get("start_new_session") and "test_probe_a.py" in argv:
                    asked.append(argv)
                    raise refusal
                return start(argv, *a, **k)
            before = len(NOT_COUNTED)
            try:
                with self.subTest(refusal=refusal), tempfile.TemporaryDirectory() as d:
                    for x in "ab":
                        with open(os.path.join(d, f"test_probe_{x}.py"), "w", encoding="utf-8") as f:
                            f.write("import unittest\n\nclass T(unittest.TestCase):\n"
                                    f"    def test_probe_{x}_passes(self):\n        pass\n")
                    with mock.patch.object(subprocess, "Popen", refused):
                        ran = names_that_ran(d)
                    self.assertEqual(len(asked), 1, "the planted refusal was not asked once, so this test read nothing")
                    self.assertEqual(ran, {"test_probe_b_passes"})
                    line = ("test_probe_a.py: the gate could not start it at the head of a group of its own here "
                            f"({type(refusal).__name__}: {refusal}), so none of its tests counts as passed (R249)")
                    self.assertEqual(NOT_COUNTED[before:], [line])
                    self.assertIn(line, why_not_passed({"test_probe_a_passes"}))
            finally:
                del NOT_COUNTED[before:]
        # only what the start itself raises as an OSError is read as a refusal: anything else still stops the gate
        for other in (ValueError("a planted fault"), KeyboardInterrupt()):
            with self.subTest(other=other), mock.patch.object(subprocess, "Popen", side_effect=other):
                with self.assertRaises(type(other)):
                    OwnGroup([sys.executable, "-c", "pass"], subprocess.DEVNULL)

    def test_G9_26_the_gate_takes_a_job_for_ended_only_once_windows_reads_it_empty(self):
        # On Windows 11 (2026-12-16, the whole run) the processes of an ended job still held the test file's output
        # file, so its folder could not be deleted (error 32) and that error took the place of the gate's words. Close
        # now waits until Windows reads the job empty; an answer not read is never taken as none, and at the limit the
        # gate says which it was. Windows' calls are stood in, so the wait itself is held on every system.
        class Job:
            def __init__(self, answers):
                self.answers, self.calls = list(answers), []

            def QueryInformationJobObject(self, job, kind, ref, size, nothing):
                self.calls.append(("read", job, kind))
                left = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
                if left is None:
                    return 0
                ref._obj.ActiveProcesses = left
                return 1

            def TerminateJobObject(self, job, code):
                self.calls.append(("end", job))
                return 1

            def CloseHandle(self, job):
                self.calls.append(("close", job))
                return 1
        for answers, said in (([2, 1, 0], None), ([None], "whether every process of its job had ended could not be read"),
                              ([None, 3, None], "whether every process of its job had ended could not be read"),
                              ([1], "processes of its job were still running"), ([None, 1], "processes of its job were still running")):
            with self.subTest(answers=answers):
                group = OwnGroup.__new__(OwnGroup)
                group.job, group.k, group.proc = 7, Job(answers), None
                with mock.patch.object(OwnGroup, "EMPTY_LIMIT", 0.3):
                    if said is None:
                        group.close("test_probe.py")
                    else:
                        with self.assertRaises(AssertionError) as e:
                            group.close("test_probe.py")
                        self.assertEqual(str(e.exception), f"test_probe.py: {said} 0.3 seconds after the job was ended (R249): "
                                                           "nothing of it counts")
                calls = group.k.calls
                self.assertEqual((calls[0], calls[-1], group.job), (("end", 7), ("close", 7), None), calls)
                reads = [c for c in calls if c[0] == "read"]
                self.assertTrue(reads and all(c == ("read", 7, 1) for c in reads), calls)
                if said is None:
                    self.assertEqual(len(reads), 3, "read until the job is empty, and no longer")

    @not_for("Windows", "it ends a test file's Job Object when the gate ends (G9.26)")
    def test_G9_32_a_gate_stopped_by_hand_or_by_its_own_error_leaves_nothing_of_its_test_file(self):
        # R283 (2026-12-12): since R249 each test file is at the head of a session of its own, so a Ctrl-C in the gate's
        # terminal ended the gate and left the test file, and what it had started, running. Here a gate runs one
        # planted test file that has started a process; each way the gate can be stopped is really done to it, and
        # 2 seconds after its end the file's group is read: none left, some left, or could not be read, which is
        # never taken as none.
        import signal

        def as_a_terminal_starts_it():  # seen 2026-12-20: a shell's "&" can leave Ctrl-C ignored in every child
            for n in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):
                signal.signal(n, signal.SIG_DFL)
        gate = ("import os, signal, sys, unittest\n"
                "sys.path.insert(0, sys.argv[1])\n"
                "import test_strand\n"
                "planted, how = sys.argv[2:4]\n"
                "class Early(test_strand.OwnGroup):\n"
                "    def __init__(self, *a):\n"
                "        super().__init__(*a)\n"
                "        test_strand.wait_for_file(os.path.join(planted, 'child.pid'), 60)\n"
                "        os.kill(os.getpid(), signal.SIGTERM)\n"
                "class Breaks(test_strand.OwnGroup):\n"
                "    def wait(self, name, limit):\n"
                "        test_strand.wait_for_file(os.path.join(planted, 'child.pid'), 60)\n"
                "        raise RuntimeError('a planted error of the gate')\n"
                "test_strand.OwnGroup = {'early': Early, 'error': Breaks}.get(how, test_strand.OwnGroup)\n"
                "class T(unittest.TestCase):\n"
                "    def test_gate(self):\n"
                "        test_strand.names_that_ran(planted)\n"
                "unittest.main(argv=['gate'])\n")
        ways = [("a Ctrl-C: SIGINT to the gate's whole group", "wait", signal.SIGINT, True, {-signal.SIGINT, 130}),
                ("SIGTERM to the gate alone", "wait", signal.SIGTERM, False, {-signal.SIGTERM}),
                ("SIGHUP to the gate alone", "wait", signal.SIGHUP, False, {-signal.SIGHUP}),
                ("SIGTERM while the file is being started", "early", None, False, {-signal.SIGTERM}),
                ("the gate's own error", "error", None, False, {1})]
        for said, how, num, to_group, ends in ways:
            with self.subTest(said), tempfile.TemporaryDirectory() as d:
                child_pid, head_pid = os.path.join(d, "child.pid"), os.path.join(d, "head.pid")
                # a gate a signal ends at once takes none of its own temporary folders away: they lie in this test's
                own = os.path.join(d, "tmp")
                os.mkdir(own)
                with open(os.path.join(d, "test_probe.py"), "w", encoding="utf-8") as f:
                    f.write("import os, subprocess, sys, time, unittest\n\n"
                            "class T(unittest.TestCase):\n"
                            "    def test_probe_goes_on(self):\n"
                            f"        with open({head_pid!r}, 'w') as f:\n"
                            "            f.write(str(os.getpid()))\n"
                            "        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])\n"
                            f"        with open({child_pid!r} + '.new', 'w') as f:\n"
                            "            f.write(str(child.pid))\n"
                            f"        os.replace({child_pid!r} + '.new', {child_pid!r})\n"
                            "        time.sleep(300)\n")
                with open(os.path.join(d, "said.txt"), "wb") as out:
                    proc = subprocess.Popen([sys.executable, "-c", gate, TESTS, d, how], stdin=subprocess.DEVNULL,
                                            stdout=out, stderr=out, env=dict(os.environ, TMPDIR=own), start_new_session=True,
                                            preexec_fn=as_a_terminal_starts_it)
                head = None
                try:
                    wait_for_file(child_pid, 60)
                    head = int(fread(head_pid))
                    if num is not None:
                        self.assertEqual(group_left(head)[0], "some left", "the planted file was not seen running")
                        (os.killpg if to_group else os.kill)(proc.pid, num)
                    code = proc.wait(timeout=60)
                    time.sleep(2)
                    self.assertEqual(group_left(head), ("none left", []), said)
                    self.assertIn(code, ends, fread(os.path.join(d, "said.txt")))
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    for pid in group_left(head)[1] if head else []:  # the file's own run names this folder, its child this line
                        Held(pid, d, "import time; time.sleep(300)").end()
                    proc.wait(timeout=60)
        # could not be read is never none left
        for bad in (mock.Mock(side_effect=FileNotFoundError("ps")), mock.Mock(side_effect=subprocess.TimeoutExpired("ps", 30)),
                    mock.Mock(return_value=subprocess.CompletedProcess([], 1, "", "a planted failure")),
                    mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", "")),
                    mock.Mock(return_value=subprocess.CompletedProcess([], 0, "1 1 S\nnot a process line\n", ""))):
            with mock.patch.object(subprocess, "run", bad):
                self.assertEqual(group_left(999999), ("could not be read", []))
        # only a group the gate made itself is ever sent a signal, and one whose head was waited on is sent none
        with mock.patch.object(os, "killpg") as sent:
            for never in (0, 1, -1, -5, os.getpgrp(), None, "77", True):
                with self.subTest(never=never), self.assertRaises(ValueError):
                    end_group(never)
            group = OwnGroup([sys.executable, "-c", "pass"], subprocess.DEVNULL)
            self.assertEqual(group.wait("test_probe.py", 60), 0)
            group.end()
            group.close()
            self.assertEqual(sent.mock_calls, [])
        # every signal named is taken while a test file runs and given back after; one told to be ignored stays so
        nums = [getattr(signal, x) for x in STOPS]
        before = {n: signal.getsignal(n) for n in nums}
        try:
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
            with GateStopped() as stopped:
                self.assertEqual({n for n in nums if signal.getsignal(n) == stopped.take},
                                 {n for n in nums if before[n] != signal.SIG_IGN} - {signal.SIGHUP})
                self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
            self.assertEqual({n: signal.getsignal(n) for n in nums}, {**before, signal.SIGHUP: signal.SIG_IGN})
        finally:
            signal.signal(signal.SIGHUP, before[signal.SIGHUP])

    def test_G9_14_a_run_that_ends_early_or_prints_a_pass_is_never_green(self):
        """R169 (the gate recipe's eighth and ninth cases, 2026-11-24). Ninth: a test (or the tool under test,
        a parent leaving after a fork) calls os._exit(0): exit 0, no summary, and a gate in the same process never
        ran; seen green on this repository's own CI step before R169. Each other file now runs in its own process
        and counts only from the outcome written at its end: the early end fails the gate. Eighth: a test writes a
        line shaped like the runner's report for a name no file defines: outcomes come from the runner's result,
        never its text. And the CI step is green only with each file's "Ran" and "OK" lines and the gate's own
        last line, which it writes only after its whole run."""
        early = ("import os, unittest\n\n"
                 "class T(unittest.TestCase):\n"
                 "    def test_a_ends_early(self):\n"
                 "        os._exit(0)\n\n"
                 "    def test_b_after(self):\n"
                 "        pass\n")
        printed = ("import sys, unittest\n\n"
                   "class T(unittest.TestCase):\n"
                   "    def test_probe_writes(self):\n"
                   "        sys.stderr.write('test_probe_ghost (test_probe.T.test_probe_ghost) ... ok\\n')\n")
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "test_probe.py"), "w", encoding="utf-8") as f:
                f.write(early)
            with self.assertRaises(AssertionError) as caught:
                names_that_ran(d)
            self.assertIn("ended before its run finished (exit 0, no outcome written)", str(caught.exception))
            with open(os.path.join(d, "test_probe.py"), "w", encoding="utf-8") as f:
                f.write(printed)
            self.assertEqual(names_that_ran(d), {"test_probe_writes"})
        step = fread(os.path.join(ROOT, ".github", "workflows", "tests.yml"))
        # R341: the CI step is tests/ci_job.py, whose reads of these lines G9.38 plants one by one
        self.assertIn('          python tests/ci_job.py . "$RUNNER_TEMP"\n', step)
        # R184: the last line says passed only when the run succeeded AND each of the READERS itself passed
        me = fread(__file__)
        self.assertIn("    ok = result.wasSuccessful() and not unasked\n", me)
        self.assertIn('print(f"gate: {\'passed\' if ok else \'FAILED\'}', me)
        # R184: a run narrowed by name asks only the READERS it was given and says it was narrowed; one given still
        # must pass (named alone it cannot: it counts only after the whole file, so the run is red and names it)
        reader = "test_PROMISES_every_built_row_names_a_test_that_ran_at_any_version"
        for spec, rc, tail, named in (
                ("Strand.test_no_test_file_defines_one_name_twice", 0,
                 "gate: passed: 1 test(s) of the gate, narrowed to the tests named, 0 of the 3 row checks among them",
                 False),
                (f"Promises.{reader}", 1,
                 "gate: FAILED: 1 test(s) of the gate, narrowed to the tests named, 1 of the 3 row checks among them",
                 True)):
            with self.subTest(narrowed=spec):
                r = subprocess.run([sys.executable, __file__, spec], cwd=ROOT, capture_output=True, text=True,
                                   timeout=120, encoding="utf-8")
                said = (r.stdout + r.stderr)[-3000:]
                self.assertEqual(r.returncode, rc, said)
                self.assertEqual(r.stdout.splitlines()[-1:], [tail], said)
                self.assertEqual(f"gate: {reader} did not pass, so no row was asked" in r.stdout, named, said)

    def test_no_test_file_defines_one_name_twice(self):
        for name in sorted(os.listdir(TESTS)):
            if name.startswith("test_") and name.endswith(".py"):
                self.assertEqual(defined_twice(os.path.join(TESTS, name)), [], f"{name} defines a test name twice")

    @not_for("Windows", "it makes a repository of its own with git, which is not on this computer", when=shutil.which("git") is None)
    def test_G9_19_the_suite_runs_with_the_tag_at_its_head_before_the_push(self):
        # Row R219 (the family's rule of 2026-11-26). The script runs on a scratch repository with a local tag, as it
        # is and with a failing test planted; the release steps name it before the tag is pushed. Row R317: the tag is
        # lightweight, since git 2.49 and later warn "is not a commit!" on a clone of an annotated tag (the stand-in
        # gate reads the tag's kind in the clone, and the steps make no annotated tag).
        script = os.path.join(ROOT, "scripts", "tag_head_suite.py")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in ("GIT_CONFIG_GLOBAL",
                                                                                         "GIT_CONFIG_NOSYSTEM")}
        env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        files = {
            "test_a.py": "import unittest\nclass A(unittest.TestCase):\n    def test_a(self):\n        pass\n"
                         "if __name__ == '__main__':\n    unittest.main()\n",
            # a stand-in gate: its own last line, as the real one writes it, after its run
            "test_strand.py": "import subprocess, sys, unittest\nclass G(unittest.TestCase):\n"
                              "    def test_tag_at_head(self):\n"
                              "        out = subprocess.run(['git', 'describe', '--tags', '--exact-match', 'HEAD'],"
                              " capture_output=True, text=True, encoding='utf-8').stdout.strip()\n"
                              "        kind = subprocess.run(['git', 'cat-file', '-t', 'v9.9.9'],"
                              " capture_output=True, text=True, encoding='utf-8').stdout.strip()\n"
                              "        self.assertEqual((out, kind), ('v9.9.9', 'commit'))\n"
                              "if __name__ == '__main__':\n    r = unittest.main(exit=False).result\n"
                              "    print('gate: ' + ('passed' if r.wasSuccessful() else 'FAILED') + ': 1 test(s)')\n"
                              "    sys.exit(0 if r.wasSuccessful() else 1)\n"}
        with tempfile.TemporaryDirectory() as d:
            run = lambda *a: subprocess.run(a, cwd=d, env=env, capture_output=True, text=True, encoding="utf-8")
            os.mkdir(os.path.join(d, "tests"))
            for name, body in files.items():
                with open(os.path.join(d, "tests", name), "w", encoding="utf-8") as f:
                    f.write(body)
            run("git", "init", "-q"); run("git", "add", "."); run("git", "commit", "-qm", "r")
            run("git", "tag", "v0.0.1")  # a tag the source holds: the fresh clone takes none of them
            good = run("git", "rev-parse", "HEAD").stdout.strip()
            r = run(sys.executable, script, "v9.9.9", "--source", d)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("lightweight tag v9.9.9 made there only", r.stdout)
            self.assertIn("ok tests/test_a.py: Ran 1 test in 0.", r.stdout)
            self.assertIn("ok the gate: gate: passed: 1 test(s)", r.stdout)
            self.assertTrue(r.stdout.rstrip().splitlines()[-1].startswith("ok: the whole suite passed with v9.9.9"))
            self.assertLess(r.stdout.index("test_a.py"), r.stdout.index("ok the gate"), "every file, then the gate")
            self.assertEqual(run("git", "tag", "--list").stdout, "v0.0.1\n", "the tag is made in the clone only")
            # a failing test planted: it stops the run before the gate, and nothing is tagged here
            with open(os.path.join(d, "tests", "test_b.py"), "w", encoding="utf-8") as f:
                f.write(files["test_a.py"].replace("pass", "self.fail('planted')").replace("class A", "class B"))
            run("git", "add", "."); run("git", "commit", "-qm", "planted")
            r = run(sys.executable, script, "v9.9.9", "--source", d)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            stop = [x for x in r.stdout.splitlines() if x.startswith("STOP: ")]
            self.assertEqual(len(stop), 1, r.stdout)
            self.assertIn("tests/test_b.py failed", stop[0])
            self.assertNotIn("ok the gate", r.stdout)
            self.assertNotIn("ok: the whole suite passed", r.stdout)
            self.assertEqual(run("git", "tag", "--list").stdout, "v0.0.1\n", "a stop tags nothing here either")
            kept = re.search(r"outside the clone (\S+), which is kept", stop[0]).group(1)
            self.assertTrue(os.path.isdir(kept), kept)
            unlink = os.unlink

            def as_on_windows(path, *, dir_fd=None):  # Windows refuses to delete a read-only file (its error 5)
                if not os.stat(path, dir_fd=dir_fd, follow_symlinks=False).st_mode & stat.S_IWUSR:
                    raise PermissionError(13, "Access is denied", path)
                return unlink(path, dir_fd=dir_fd)
            with mock.patch.object(os, "unlink", as_on_windows):  # git writes its objects read-only (the rig 2026-12-16)
                rmtree_whole(kept)
            self.assertFalse(os.path.lexists(kept), "the kept clone is taken away whole")
            # the commit named is the one tagged: the good commit still passes from behind the planted one
            r = run(sys.executable, script, "v9.9.9", good, "--source", d)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(f"head {good}", r.stdout)
        # the release steps name it, before the tag is pushed
        steps = fread(os.path.join(ROOT, "docs", "release-steps.md"))
        self.assertIn("python3 scripts/tag_head_suite.py vX.Y.Z", steps)
        self.assertLess(steps.index("scripts/tag_head_suite.py"), steps.index("git push origin vX.Y.Z"))
        self.assertIn("\n       git tag vX.Y.Z COMMIT\n", steps)  # R317: lightweight
        self.assertNotIn("git tag -a", steps)

    def test_G9_27_the_gate_runs_on_apples_python_with_nothing_written_under_the_home(self):
        # R263: Apple's python3 3.9.6 keeps byte-code under the person's home in every run without -E or -I (seen
        # 2026-12-10 on macOS 13.7.8: built into the interpreter, so a child gets it too unless PYTHONPYCACHEPREFIX
        # names another place). Here the gate runs in a child Python given that same setting by -X and, for its own
        # children, by PYTHONPYCACHEPREFIX, both pointing under a stand-in home; the one test it runs starts a child of
        # its own (a probe file, run as the gate runs every other test file). A byte-code file planted where that child
        # would read version_places from must stay as planted. What the Python writes as it starts, before the gate's
        # first line (encodings, site and the like), is the person's Python at work in every run, not the gate: a run
        # of that Python that does nothing writes it first, and from there the gate's run adds or changes nothing.
        import importlib.util
        with tempfile.TemporaryDirectory() as d:
            prefix = os.path.join(d, "home", "Library", "Caches", "com.apple.python")
            was = sys.pycache_prefix
            try:
                sys.pycache_prefix = prefix
                planted = importlib.util.cache_from_source(os.path.join(TESTS, "version_places.py"))
            finally:
                sys.pycache_prefix = was
            os.makedirs(os.path.dirname(planted))
            with open(planted, "wb") as f:
                f.write(b"planted, not byte-code")
            stamp = os.stat(planted).st_mtime_ns
            env = dict(os.environ, PYTHONPYCACHEPREFIX=prefix)
            env.pop("PYTHONDONTWRITEBYTECODE", None)
            subprocess.run([sys.executable, "-X", f"pycache_prefix={prefix}", "-c", "pass"],
                           cwd=ROOT, env=env, check=True, timeout=60)

            def files():
                return {os.path.relpath(os.path.join(w, n), prefix): (os.stat(os.path.join(w, n)).st_size,
                                                                      os.stat(os.path.join(w, n)).st_mtime_ns)
                        for w, _, ns in os.walk(prefix) for n in ns}
            before = files()
            r = subprocess.run([sys.executable, "-X", f"pycache_prefix={prefix}", os.path.join(TESTS, "test_strand.py"),
                                "Strand.test_G9_6_b_why_a_test_did_not_pass_reaches_the_gates_message"],
                               cwd=ROOT, env=env, capture_output=True, text=True, timeout=120, encoding="utf-8")
            said = (r.stdout + r.stderr)[-3000:]
            with self.subTest("the gate's run ends passed"):
                self.assertEqual(r.returncode, 0, said)
                self.assertIn("gate: passed: 1 test(s) of the gate", r.stdout, said)
            with self.subTest("nothing written under the stand-in home"):
                after = files()
                self.assertIn(os.path.relpath(planted, prefix), before)
                self.assertEqual(sorted(set(after) - set(before)), [], said)
                self.assertEqual(sorted(k for k in before if after.get(k) != before[k]), [], said)
            with self.subTest("the planted byte-code file is not read and not replaced"):
                with open(planted, "rb") as f:
                    self.assertEqual(f.read(), b"planted, not byte-code")
                self.assertEqual(os.stat(planted).st_mtime_ns, stamp)

    def test_G9_35_the_tests_start_gits_own_bash_found_from_git_never_by_a_search(self):
        # R288: on Windows a bare "bash" is found in Windows' own folders before the PATH, and where WSL is there its
        # bash.exe in System32 starts Linux. The tests take the bash of the git they use, from that git's folder; MinGit
        # has none, and then there is none, whatever a search would find. Made folders stand in for each Git.
        def made(root, *files):
            for f in files:
                os.makedirs(os.path.join(root, os.path.dirname(f)), exist_ok=True)
                open(os.path.join(root, f), "w", encoding="utf-8").close()
            return root
        with tempfile.TemporaryDirectory() as d:
            win = made(os.path.join(d, "Windows"), "System32/bash.exe", "System32/git.exe")  # WSL's launcher, found first
            full = made(os.path.join(d, "Git"), "cmd/git.exe", "bin/bash.exe", "usr/bin/bash.exe", "mingw64/bin/git.exe")
            usr = made(os.path.join(d, "GitUsr"), "mingw64/bin/git.exe", "usr/bin/bash.exe")
            mingit = made(os.path.join(d, "MinGit"), "cmd/git.exe", "mingw64/bin/git.exe", "usr/bin/sh.exe")
            under = made(os.path.join(win, "Git"), "cmd/git.exe", "bin/bash.exe")
            real = os.path.realpath
            path = os.pathsep.join([os.path.join(win, "System32"), os.path.join(mingit, "cmd")])
            cases = (("Git for Windows, its cmd folder", os.path.join(full, "cmd", "git.exe"), real(os.path.join(full, "bin", "bash.exe"))),
                     ("Git for Windows, its mingw64 folder", os.path.join(full, "mingw64", "bin", "git.exe"), real(os.path.join(full, "bin", "bash.exe"))),
                     ("a Git with usr\\bin\\bash only", os.path.join(usr, "mingw64", "bin", "git.exe"), real(os.path.join(usr, "usr", "bin", "bash.exe"))),
                     ("MinGit, WSL's bash first on the PATH", os.path.join(mingit, "cmd", "git.exe"), None),
                     ("a git in Windows' own folder", os.path.join(win, "System32", "git.exe"), None),
                     ("a Git under Windows' own folder", os.path.join(under, "cmd", "git.exe"), None))
            for what, git, want in cases:
                with self.subTest(what), mock.patch.dict(os.environ, {"PATH": path}):
                    self.assertEqual(windows_waits.git_bash(git, "nt", win), want)
            with mock.patch.object(windows_waits.shutil, "which", lambda name: None):
                self.assertIsNone(windows_waits.git_bash(None, "nt", win), "no git: no bash")
            with mock.patch.object(windows_waits.shutil, "which", lambda name: {"git": os.path.join(mingit, "cmd", "git.exe"),
                                                                                "bash": os.path.join(win, "System32", "bash.exe")}[name]):
                self.assertIsNone(windows_waits.git_bash(None, "nt", win), "a search's bash is never the answer")
                with mock.patch.object(windows_waits.os, "name", "nt"), mock.patch.dict(os.environ, {"SystemRoot": win}):
                    with self.assertRaises(AssertionError) as e:
                        windows_waits.bash_here()
                    self.assertIn("no bash of Git's own here", str(e.exception))
        self.assertEqual(windows_waits.git_bash(system="posix"), shutil.which("bash"))
        # and no test file starts a bare "bash": read in every .py file of the tests folder, a call to a starter
        # (run, Popen, call, check_call, check_output, started) whose program is the word "bash", given alone
        # (run("bash", ...)) or as the first item of a list or tuple (run(["bash", ...]), started(self, ["bash", ...])).
        starters = {"run", "Popen", "call", "check_call", "check_output", "started"}

        def bare(node):
            if isinstance(node, ast.Constant):
                return node.value == "bash"
            return isinstance(node, (ast.List, ast.Tuple)) and bool(node.elts) and bare(node.elts[0])
        read, found = [], []
        for name in sorted(os.listdir(TESTS)):
            if not name.endswith(".py"):
                continue
            read.append(name)
            for call in ast.walk(ast.parse(fread(os.path.join(TESTS, name)), name)):
                if not isinstance(call, ast.Call):
                    continue
                callee = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
                if callee in starters and any(bare(a) if isinstance(a, (ast.List, ast.Tuple)) else i == 0 and bare(a)
                                              for i, a in enumerate(call.args)):
                    found.append(f"{name} line {call.lineno}: {callee}")
        self.assertIn("test_minions.py", read, "the read reaches every test file")
        self.assertEqual(found, [], "a bare bash start; take it from windows_waits.bash_here()")

    def test_G9_36_a_test_skipped_on_windows_names_the_open_row_it_waits_for(self):
        # Row R289: 272 of 369 tests failed on GitHub's Windows image and no row held one. Each then carried the mark
        # waits_for_windows(row), until row R288. Here every mark of every test file is read against PROMISES.json and against the
        # version the tool itself names for Windows, and no test may hide a check behind an if on the system instead.
        files = {n: fread(os.path.join(TESTS, n)) for n in sorted(os.listdir(TESTS))
                 if n.startswith("test_") and n.endswith(".py")}
        rows = {r["id"]: r for r in jload(os.path.join(ROOT, "PROMISES.json"))["rows"]}
        tool = fread(os.path.join(ROOT, "scripts", "minions.py"))
        planned = re.search(r'^WINDOWS_PLANNED = "([0-9.]+)"', tool, re.M).group(1)
        self.assertEqual(windows_waits.UNTIL, planned)
        self.assertEqual(windows_wait_faults(files, rows, planned), [])
        # what the mark does: on Windows a skip whose reason names the row and the version, elsewhere nothing at all
        def probe():
            pass
        with mock.patch.object(windows_waits.os, "name", "posix"):
            self.assertIs(windows_waits.waits_for_windows("R1")(probe), probe)
            self.assertFalse(getattr(probe, "__unittest_skip__", False))
        with mock.patch.object(windows_waits.os, "name", "nt"):
            marked = windows_waits.waits_for_windows("R1")(probe)
        self.assertTrue(marked.__unittest_skip__)
        self.assertEqual(marked.__unittest_skip_why__, f"not on Windows until {planned}: row R1")
        # each fault planted, never in a real file; the good one first, so a reader that finds nothing is seen too
        good = {"R1": {"id": "R1", "ship_in": planned, "test": ""}}
        one = "class T:\n    @waits_for_windows({})\n    def test_x(self):\n        pass\n"
        self.assertEqual(windows_marks(one.format('"R1"')), ([("test_x", "R1")], []))  # row R288 left no real mark to find
        self.assertEqual(windows_wait_faults({"t.py": one.format('"R1"')}, good, planned), [])
        hidden = "def test_x(self):\n    if {}:\n        {}\n    self.fail()\n"
        for name, text, rows_there, want in (
                ("no such row", one.format('"R2"'), good, "row R2 is not in PROMISES.json"),
                ("a built row", one.format('"R1"'), {"R1": {**good["R1"], "test": "test_y"}}, "row R1 is built"),
                ("another version", one.format('"R1"'), {"R1": {**good["R1"], "ship_in": "0.9.9"}}, "due in 0.9.9"),
                ("a row not written out", one.format("ROW"), good, "does not write its row out"),
                ("no row", one.format(""), good, "does not write its row out"),
                ("on a class", '@waits_for_windows("R1")\nclass T:\n    pass\n', good, "not on a test"),
                ("by another call", 'x = waits_for_windows("R1")\n', good, "not on a test"),
                ("an if that returns", hidden.format('os.name == "nt"', "return"), good, "an if on the system"),
                ("an if that skips", hidden.format('sys.platform == "win32"', 'self.skipTest("no")'), good,
                 "an if on the system"),
                ("an if that raises a skip", hidden.format('platform.system() == "Windows"',
                                                           'raise unittest.SkipTest("no")'), good, "an if on the system")):
            with self.subTest(plant=name):
                got = windows_wait_faults({"t.py": text}, rows_there, planned)
                self.assertTrue(any(want in g for g in got), (name, got))
        # the README's one sentence on it, whose image is the one CI runs
        readme = re.sub(r"\s+", " ", fread(os.path.join(ROOT, "README.md")))
        self.assertIn("This project's own tests run on GitHub's `windows-2025` image too. A test of something Windows "
                      "does not have (`sudo`, `systemd`, a hook written for a shell) is skipped there by its name, with "
                      "its reason, and counts as not run, never as passed.", readme)
        self.assertIn("    runs-on: windows-2025\n", fread(os.path.join(ROOT, ".github", "workflows", "tests.yml")))

    def test_G9_38_a_job_is_red_for_a_fault_only_and_prints_what_is_owed(self):
        # Row R341: in the last run on main the Windows job was green while its gate said FAILED, and a test written first
        # for a later version turned every Linux job red though nothing was broken. Here the sorter the jobs call
        # (tests/ci_job.py) is run whole, as a job runs it, on planted projects: one test file and a gate's file each.
        rows = [{"id": "R1", "codon": "G1.1", "ship_in": "0.1.0", "test": "test_G1_1_built", "promise": "A thing holds."},
                {"id": "R2", "codon": "G1.2", "ship_in": "0.3.0", "test": "", "promise": "A later thing holds."},
                {"id": "R3", "codon": "G1.3", "ship_in": "0.1.0", "test": "test_G1_3_everywhere",
                 "promise": "On Linux and Windows, a thing holds."},
                {"id": "R4", "codon": "G1.4", "ship_in": "0.1.0", "test": "test_G1_4_not_built_in_time", "promise": "It holds."},
                {"id": "R5", "codon": "G1.5", "ship_in": "0.1.0", "test": "", "promise": "It was due."},
                {"id": "R6", "codon": "G1.6", "ship_in": "0.3.0", "test": "test_G1_6_early", "promise": "Built ahead."},
                {"id": "R7", "codon": "G1.7", "ship_in": "0.1.0", "test": "test_G1_7_scoped",
                 "promise": "On Linux and macOS, a thing ends. On Windows the Job Object stays."}]
        head = "import os, sys, unittest\n\n\nclass T(unittest.TestCase):\n"
        ok = "    def test_G1_1_built(self):\n        pass\n\n"
        red = "    def {}(self):\n        self.fail('planted')\n\n"
        unrun = "    @unittest.skip({!r})\n    def {}(self):\n        pass\n\n"
        end = "\n\nif __name__ == '__main__':\n    unittest.main()\n"
        good_gate = "gate: passed: 1 test(s) of the gate"

        def job(body, gate=good_gate, system="Linux", strand="", more_rows=()):
            """What the sorter says and its exit, over a planted project whose gate's file ends in these lines."""
            with tempfile.TemporaryDirectory() as d:
                for sub in ("tests", "scripts", "logs"):
                    os.mkdir(os.path.join(d, sub))
                for rel, text in (("scripts/minions.py", 'VERSION = "0.1.5"\n'),
                                  ("PROMISES.json", json.dumps({"rows": rows + list(more_rows)})),
                                  ("tests/test_one.py", head + body + end),
                                  ("tests/test_strand.py", head + "    def test_the_gate(self):\n        pass\n\n" + strand
                                   + "\n\nif __name__ == '__main__':\n    r = unittest.main(exit=False).result\n"
                                   + "    print('not run here: test_one.py: test_x (why)', file=sys.stderr, flush=True)\n"
                                   + f"    print({gate!r}, flush=True)\n"
                                   + "    sys.exit(0 if r.wasSuccessful() and 'passed' in " + repr(gate) + " else 1)\n")):
                    with open(os.path.join(d, rel), "w", encoding="utf-8") as f:
                        f.write(text)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = ci_job.main([d, os.path.join(d, "logs")], system=system)
                return code, out.getvalue()
        waits = "not on Windows until 0.3.0: row R2"
        unasked = "gate: test_reader did not pass, so no row was asked whether its test passed (R184)\n"
        failed = "gate: FAILED: 1 test(s) of the gate"
        for name, kw, code, want in (
                ("all passed", dict(body=ok), 0, ["owed, not a fault (0)", "faults (0)"]),
                ("red first, its row due later", dict(body=ok + red.format("test_G1_2_later")), 0,
                 ["owed, not a fault (1)", "R2, due in 0.3.0 (1): test_G1_2_later failed", "faults (0)"]),
                ("a built row's test failed", dict(body=red.format("test_G1_1_built")), 1,
                 ["::error::test_one.py: test_G1_1_built failed: row R1 is built"]),
                ("a row built ahead of its version failed", dict(body=red.format("test_G1_6_early")), 1, ["row R6 is built"]),
                ("a row due by now and not built", dict(body=red.format("test_G1_5_late")), 1, ["row R5 was due in 0.1.0"]),
                ("a failing test no row names", dict(body=red.format("test_plain")), 1, ["test_plain failed: no row names it"]),
                ("a part of a built row's test", dict(body=ok + "    def test_G1_3_everywhere(self):\n        for i in (1, 2):\n"
                 "            with self.subTest(i=i):\n                self.assertEqual(i, 1)\n\n"), 1, ["row R3 is built"]),
                ("an error outside any test", dict(body="    @classmethod\n    def setUpClass(cls):\n        raise OSError('x')\n\n"
                 + ok), 1, ["no test's name"]),
                ("a file that ended early", dict(body="    def test_G1_1_built(self):\n        os._exit(0)\n\n"), 1,
                 ["test_one.py ended without its runner's summary"]),
                ("a skip that waits for a later row", dict(body=ok + unrun.format(waits, "test_G1_4_not_built_in_time"), system="Windows"),
                 0, ["R2, due in 0.3.0 (1): test_G1_4_not_built_in_time not run here", "faults (0)"]),
                ("a skip that waits for a built row", dict(body=unrun.format("not on Windows until 0.1.0: row R1", "test_G1_4_not_built_in_time"),
                 system="Windows"), 1, ["waits for row R1, which is built"]),
                ("a skip that waits for no such row", dict(body=unrun.format("not on Windows until 0.1.0: row R99", "test_G1_1_built"),
                 system="Windows"), 1, ["row R99 is not in PROMISES.json"]),
                ("a skip with no kind", dict(body=unrun.format("not today", "test_G1_1_built")), 1,
                 ["says neither the open row it waits for nor that it is not for this system"]),
                ("a skip with no kind, its own row due later", dict(body=unrun.format("not today", "test_G1_2_later")), 1,
                 ["says neither the open row it waits for nor that it is not for this system"]),
                ("not for a system its row does not name", dict(body=unrun.format("not for Windows: os.kill", "test_G1_1_built"),
                 system="Windows"), 0, ["not for Windows (1): test_G1_1_built", "owed, not a fault (0)", "faults (0)"]),
                ("not for a system its row names", dict(body=unrun.format("not for Windows: os.kill", "test_G1_3_everywhere"),
                 system="Windows"), 1, ["row R3 names Windows"]),
                ("not for Linux, which every row is for", dict(body=unrun.format("not for Linux: no", "test_G1_1_built")), 1,
                 ["row R1 names Linux"]),
                ("a row that opens with its systems", dict(body=unrun.format("not for Windows: a session", "test_G1_7_scoped"),
                 system="Windows"), 0, ["not for Windows (1): test_G1_7_scoped"]),
                ("not for a system this is not", dict(body=unrun.format("not for Windows: no", "test_G1_1_built")), 1,
                 ["it ran on Linux"]),
                ("not for this system, and no row", dict(body=unrun.format("not for Windows: no", "test_plain"), system="Windows"), 1,
                 ["no row names it"]),
                ("the gate's FAILED with nothing owed", dict(body=ok, gate=failed), 1, ["the gate's last line is"]),
                ("the gate's FAILED over readers that wait", dict(body=ok, gate=unasked + failed, system="Windows",
                 strand=unrun.format(waits, "test_reader")), 0, ["R2, due in 0.3.0 (1): test_reader not run here", "faults (0)"]),
                ("the gate's FAILED over a reader that does not", dict(body=ok, gate=unasked + failed, system="Windows"), 1,
                 ["test_reader did not pass"]),
                ("the gate's file red first", dict(body=ok, gate=failed, strand=red.format("test_G1_2_later")), 0,
                 ["R2, due in 0.3.0 (1): test_G1_2_later failed", "faults (0)"]),
                ("no last line of the gate", dict(body=ok, gate="nothing"), 1, ["the gate's own last line is not there"])):
            with self.subTest(world=name):
                got, said = job(**kw)
                self.assertEqual(got, code, (name, said))
                for x in want:
                    self.assertIn(x, said, name)
                self.assertEqual("::error::" in said, code == 1, said)  # red only with its fault printed, and the reverse
                self.assertEqual(ci_job.KNOWN_RED in said, code == 0 and "gate: FAILED" in kw.get("gate", ""), said)
        # every file runs to its end, also after a red one, and each outcome stays in the log by its name
        code, said = job(red.format("test_G1_1_built"))
        self.assertIn("test_the_gate", said)
        self.assertIn(good_gate, said)
        # a skip the log does not show by its test's name is not passed over: the counts must meet
        log = ("test_a (t.T.test_a) ... words of a program\nskipped 'not today'\n\n" + "-" * 70
               + "\nRan 1 test in 0.001s\n\nOK (skipped=1)\n")
        self.assertTrue(any("1 skipped, and 0 could be read" in x for x in ci_job.read_log(log, 0)["problems"]))

        # every skip written in this project's own tests is one of the two kinds, read here on every system, and one
        # that says "not for" a system stands on no test whose row names it
        real = {r["id"]: r for r in jload(os.path.join(ROOT, "PROMISES.json"))["rows"]}
        files = {n: fread(os.path.join(TESTS, n)) for n in sorted(os.listdir(TESTS))
                 if n.startswith("test_") and n.endswith(".py")}
        marks, faults = written_skips(files, real)
        self.assertEqual(faults, [])
        self.assertIn(("test_G4_4_no_sleep_during_a_job", "Windows"), marks)
        one = "class T:\n    {}\n    def {}(self):\n        {}\n"
        there = {r["id"]: r for r in rows}
        for name, text, want in (
                ("a bare skip", one.format('@unittest.skip("no")', "test_G1_1_built", "pass"), "a skip with no kind"),
                ("a skip by a test on the system", one.format('@unittest.skipIf(os.name == "nt", "no")', "test_G1_1_built", "pass"),
                 "a skip with no kind"),
                ("a skip inside", one.format("# a line", "test_G1_1_built", 'self.skipTest("no")'), "a skip with no kind"),
                ("not for a system its row names", one.format('@not_for("Windows", "no")', "test_G1_3_everywhere", "pass"),
                 "row R3 names Windows"),
                ("not for, and no row", one.format('@not_for("Windows", "no")', "test_plain", "pass"), "no row names it"),
                ("only on Windows, and its row is about Linux", one.format('@only_on_windows("x")', "test_G1_1_built", "pass"),
                 "is marked only on Windows: row R1 names Linux"),
                ("not for no such system", one.format('@not_for("Plan 9", "no")', "test_G1_1_built", "pass"), "its system")):
            with self.subTest(plant=name):
                got = written_skips({"t.py": text}, there)[1]
                self.assertTrue(any(want in g for g in got), (name, got))
        self.assertEqual(written_skips({"t.py": one.format('@not_for("Windows", "no")', "test_G1_1_built", "pass")}, there),
                         ([("test_G1_1_built", "Windows")], []))

        # the jobs of every pull request that run the whole suite go through it, and none may fail without being red
        text = fread(os.path.join(ROOT, ".github", "workflows", "tests.yml"))
        parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", text.split("\njobs:\n", 1)[1], flags=re.M)
        jobs = dict(zip(parts[1::2], parts[2::2]))
        for job_name, python in (("test", "python"), ("ubuntu-26-04", "python3"), ("windows-inventory", "python")):
            self.assertRegex(jobs[job_name], rf'(?m)^ +{python} tests/ci_job\.py \. "\$RUNNER_TEMP"$', job_name)
            self.assertNotIn("for t in tests/test_*.py", jobs[job_name], job_name)
        self.assertEqual(re.findall(r"(?m)^ *continue-on-error:.*$", text), [])
        self.assertIn("this job is not red for it: the ${known%% *} tests of test_minions.py that are red here are the known ones", jobs["macos-15"])

        # one job alone may be red for a step still to come, and the promise names it; a second one cannot come in unseen
        self.assertEqual(jobs_unsorted(jobs, real["R341"]["promise"]), [])
        second = dict(jobs, **{"catalog-place": jobs["release-place"]})
        self.assertEqual(jobs_unsorted(second, real["R341"]["promise"]),
                         ["catalog-place: can be red for a tag not made yet, and R341's promise does not name it",
                          "catalog-place: a job no list of this test names"])
        self.assertEqual(jobs_unsorted(jobs, "A job is red for a fault only."),
                         ["release-place: can be red for a tag not made yet, and R341's promise does not name it"])

    def test_G9_42_a_test_file_that_leaves_something_in_the_temporary_folder_makes_its_job_red(self):
        # Row R393: this suite left six folders in the temporary folder on every run, and no run was red. The jobs' runner
        # (tests/ci_job.py) is run whole on planted projects, from a folder for temporary files that holds nothing else.
        head = "import os, tempfile, unittest\n\n\nclass T(unittest.TestCase):\n    def test_one(self):\n        {}\n"
        end = "\n\nif __name__ == '__main__':\n    r = unittest.main(exit=False).result\n    print({!r}, flush=True)\n"
        gate, still = "gate: passed: 1 test(s) of the gate", "pass"
        beside = "os.mkdir(os.path.join(os.path.dirname(tempfile.gettempdir()), {!r}))"
        for name, one, strand, want, stay in (
                ("nothing left", "os.rmdir(tempfile.mkdtemp(prefix='minions-test-'))", still, "faults (0)", []),
                ("its three names for that folder are one", "self.assertEqual({os.environ[x] for x in ('TMPDIR', 'TEMP', 'TMP')}, "
                 "{tempfile.gettempdir()})", still, "faults (0)", []),
                ("a folder left", "os.mkdir(os.path.join(tempfile.gettempdir(), 'any-name'))", still,
                 "::error::test_one.py: left 1 behind in its temporary folder: any-name\n", []),
                ("two things left by the gate's file", still, "[open(os.path.join(tempfile.gettempdir(), x), 'wb').close() for x in 'ab']",
                 "::error::test_strand.py: left 2 behind in its temporary folder: a, b\n", []),
                ("one of ours beside its folder", beside.format("minions-test-x"), still, " behind in {start}: minions-test-x\n",
                 ["minions-test-x"]),
                ("another program's beside its folder", beside.format("other-x"), still, "faults (0)", ["other-x"])):
            with self.subTest(world=name), tempfile.TemporaryDirectory() as d:
                start = os.path.join(d, "start")
                for sub in ("tests", "scripts", "logs", "start"):
                    os.mkdir(os.path.join(d, sub))
                for rel, text in (("scripts/minions.py", 'VERSION = "0.1.5"\n'), ("PROMISES.json", '{"rows": []}'),
                                  ("tests/test_one.py", head.format(one) + end.format("ended")),
                                  ("tests/test_strand.py", head.format(strand) + end.format(gate))):
                    with open(os.path.join(d, rel), "w", encoding="utf-8") as f:
                        f.write(text)
                out = io.StringIO()
                with mock.patch.object(tempfile, "tempdir", start), contextlib.redirect_stdout(out):
                    code = ci_job.main([d, os.path.join(d, "logs")], system="Linux")
                said = out.getvalue()
                self.assertIn(want.replace("{start}", start), said)
                self.assertEqual(code, 0 if want == "faults (0)" else 1, said)  # nothing else is wrong in these projects
                self.assertEqual(os.listdir(start), stay)  # the runner's own folder is gone, and it takes nothing else away
        self.assertRaises(FileNotFoundError, ci_job.names_in, os.path.join(TESTS, "not-there"))  # not read is not empty

    def test_G9_37_the_gates_own_line_is_last_and_names_before_it_the_tests_only_for_windows(self):
        # Row R339: on the 0.2.0 tree the tests only for Windows were named after the gate's own line, at exit, where every
        # Linux job of that day read the last line: red on a passing tree. The gate's real end is run here in a child, with
        # one such test, named twice as when two reads of the same file both met it.
        planted = "test_x.py: test_y (a planted reason)"
        for ok, word in ((True, "passed"), (False, "FAILED")):
            code = ("import sys; sys.path.insert(0, sys.argv[1]); import test_strand as s; "
                    f"s.NOT_RUN_HERE.extend([{planted!r}] * 2); s.say_the_end({ok}, 1, 'here')")
            with self.subTest(end=word):
                r = subprocess.run([sys.executable, "-c", code, TESTS], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, encoding="utf-8", timeout=120)
                self.assertEqual(r.stdout.splitlines(), ["not run here: " + planted, f"gate: {word}: 1 test(s) of the gate, here"])
        # a job takes the last line as it stands: nothing is set aside to find the gate's own
        own, got = "gate: passed: 1 test(s) of the gate", {"failed": []}
        for name, text, faults in (("last", f"not run here: {planted}\n{own}\n", 0), ("a line after it", f"{own}\nnot run here: {planted}\n", 1),
                                   ("another line after it", f"{own}\nwords\n", 1), ("not there", f"not run here: {planted}\n", 1)):
            with self.subTest(log=name):
                self.assertEqual(len(ci_job.gate_faults(text, got, set(), False)), faults)

    def test_G9_41_a_version_holds_every_row_test_and_proof_of_the_newest_release(self):
        """R385 (the family's rule 87): a version built on a branch that never got the last release would lose its cures,
        and no test of a lost cure is there to say so. The newest release's rows are kept in a small file."""
        kept = jload(released.FILE)
        rows, tests = jload(os.path.join(ROOT, "PROMISES.json"))["rows"], all_test_names()
        headings = re.findall(r"^## (\d+\.\d+\.\d+)\b", fread(os.path.join(ROOT, "CHANGELOG.md")), re.M)
        self.assertEqual(released.lost(kept, rows, tests, headings), [])
        # the check itself, on made-up rows: whole, then each thing taken away
        row = {"id": "R1", "test": "test_a", "proven": "seen on a day"}
        was = {"version": "0.1.1", "renamed": {}, "rows": released.held({"rows": [row]})}
        news = ["0.1.2", "0.1.1", "0.1.0"]
        self.assertEqual(released.lost(was, [row], {"test_a"}, news), [])
        for name, args, said in (
                ("the row is gone", (was, [], {"test_a"}, news), "R1: a row of 0.1.1 is not here"),
                ("its test is gone", (was, [row], {"test_b"}, news), "R1: its test in 0.1.1, test_a, is not here"),
                ("its proven line is gone", (was, [dict(row, proven="")], {"test_a"}, news), "R1: it had a proven line in 0.1.1"),
                ("the new name is gone too", (dict(was, renamed={"test_a": "test_c"}), [row], {"test_a"}, news), "nor is test_c"),
                ("the list is an older release's", (was, [row], {"test_a"}, ["0.1.3", "0.1.2", "0.1.1"]), "make it anew"),
                ("the list is empty", (dict(was, rows={}), [row], {"test_a"}, news), "nothing could be compared")):
            with self.subTest(name):
                faults = released.lost(*args)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn(said, faults[0])
        self.assertEqual(released.lost(dict(was, renamed={"test_a": "test_b"}), [row], {"test_b"}, news), [])

    def test_no_codon_is_used_twice_in_the_plan(self):
        seen = collections.Counter(re.findall(r"^\| ((?:G|INV)[0-9.]+) \|", plan_text(), re.M))
        self.assertEqual([c for c, n in seen.items() if n > 1], [], "a codon is used for two claims")


def windows_marks(text: str) -> tuple:
    """R289: (each mark that stands on a test, as (test, the row it writes out or None); the line of every other use of
    the mark's name: on a class, in a plain call, anywhere a test is not skipped by its own name)."""
    tree, on_tests, taken = ast.parse(text), [], set()
    for fn in ast.walk(tree):
        if not (isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith("test")):
            continue
        for d in fn.decorator_list:
            if isinstance(d, ast.Call) and getattr(d.func, "id", "") == "waits_for_windows":
                a = d.args[0] if len(d.args) == 1 and not d.keywords else None
                row = a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else None
                on_tests.append((fn.name, row))
                taken.add(id(d.func))
    return on_tests, [n.lineno for n in ast.walk(tree)
                      if isinstance(n, ast.Name) and n.id == "waits_for_windows" and id(n) not in taken]


def windows_wait_faults(files: dict, rows: dict, planned: str) -> list:
    """R289: what is wrong with the tests that wait for Windows support, over the test files given as name -> text."""
    out = []
    for name, text in files.items():
        marks, elsewhere = windows_marks(text)
        out += [f"{name} line {n}: the mark is not on a test" for n in elsewhere]
        for test, row in marks:
            if row is None:
                out.append(f"{name}: {test}: its mark does not write its row out")
            elif row not in rows:
                out.append(f"{name}: {test}: row {row} is not in PROMISES.json")
            elif rows[row].get("test"):
                out.append(f"{name}: {test}: row {row} is built, so the mark must go")
            elif rows[row]["ship_in"] != planned:
                out.append(f"{name}: {test}: row {row} is due in {rows[row]['ship_in']}, and Windows in {planned}")
        for fn in ast.walk(ast.parse(text)):
            if not (isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith("test")):
                continue
            for n in ast.walk(fn):
                if not (isinstance(n, ast.If) and re.search(r"\bos\.name\b|\bsys\.platform\b|\bplatform\.system\(",
                                                            ast.unparse(n.test))):
                    continue
                if any(isinstance(x, ast.Return) or "SkipTest" in ast.unparse(x) or "skipTest" in ast.unparse(x)
                       for b in n.body for x in ast.walk(b)):
                    out.append(f"{name}: {fn.name} line {n.lineno}: an if on the system ends the test early; mark the "
                               "test instead")
    return out


def texts_without_utf8(source: str, where: str = "") -> list:
    """Row R285: each call in the source that reads or writes text and does not name UTF-8, by its line: open, a text
    file made by tempfile or os.fdopen, a Path's read_text and write_text, and a child program read as text. A program
    a test holds as a text of its own is read the same way, its lines counted within it."""
    out = []
    for c in ast.walk(ast.parse(source)):
        if isinstance(c, ast.Constant) and isinstance(c.value, str) and re.search(
                r"\b(open|fdopen|read_text|write_text|NamedTemporaryFile|TemporaryFile|run|Popen|check_output)\(", c.value):
            try:
                out += texts_without_utf8(textwrap.dedent(c.value), f"{where}{c.lineno}, a program held there, line ")
            except (SyntaxError, ValueError, RecursionError):
                pass  # words, or a piece of a program
        if not isinstance(c, ast.Call):
            continue
        f, kw = c.func, {k.arg: k.value for k in c.keywords}
        of = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else ""
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
        mode = kw.get("mode") or (c.args[1] if len(c.args) > 1 else None)
        if name == "open" and of in ("os", "tarfile", "zipfile", "gzip"):
            continue  # no text
        if name == "open" and isinstance(f, ast.Attribute) and of != "io":  # a Path's: its mode comes first
            mode = kw.get("mode") or (c.args[0] if c.args else None)
        if name in ("NamedTemporaryFile", "TemporaryFile"):
            mode = kw.get("mode") or (c.args[0] if c.args else ast.Constant("w+b"))
        if name in ("open", "fdopen", "NamedTemporaryFile", "TemporaryFile"):
            if any("b" in m.value for m in ast.walk(mode or ast.Constant("r"))
                   if isinstance(m, ast.Constant) and isinstance(m.value, str)):
                continue
        elif name in ("run", "Popen", "check_output"):
            if not any(isinstance(kw.get(k), ast.Constant) and kw[k].value for k in ("text", "universal_newlines")):
                continue
        elif name not in ("read_text", "write_text"):
            continue
        named = kw.get("encoding")
        if not (isinstance(named, ast.Constant) and str(named.value).lower() in ("utf-8", "utf-8-sig", "ascii")):
            out.append(f"{where}{c.lineno}: {name}")
    return out


# R341: the skips that give neither kind of reason, because no job's whole run reaches them: one reached there is a fault.
NOT_ON_A_JOB = {
    "test_G4_16_each_hook_ends_as_it_promises_under_the_runners_shell": "as root, and no job runs as root",
    "test_G6_28_the_whole_suite_with_a_warning_at_every_command": "in the second run of the suite, the one it starts",
    "test_rule_31_every_line_every_road_printed": "in a run narrowed by name",
    "test_G9_6_the_gate_counts_only_tests_that_ran": "planted in a class of its own",
    "test_G9_35_each_test_says_on_windows_what_it_holds_there": "planted in a class of its own",
    "test_G9_30_a_test_that_fails_part_way_leaves_nothing_open": "its reason is the second kind, and names the test it would stop",
    "reads_linux": "the mark of a test that reads what Linux alone gives: its reason is the second kind",
}


JOBS = ("test", "ubuntu-26-04", "release-place", "older-tool", "skill-spec", "python-floor", "macos-15", "windows-promise",
        "windows-inventory")


def jobs_unsorted(jobs: dict, promise: str) -> list:
    """R341: the jobs of tests.yml that may be red for a step still to come and are not the promise's own exception, and the
    jobs this file does not know. A new job is read by a person, once, for what can make it red, and then named in JOBS."""
    named = re.search(r"One job is the exception, by its name: ([a-z0-9-]+),", promise)
    to_come = sorted(n for n, body in jobs.items() if "is not a tag of this repository yet" in body)
    out = [f"{n}: can be red for a tag not made yet, and R341's promise does not name it" for n in to_come
           if not named or n != named.group(1)]
    return out + [f"{n}: a job no list of this test names" for n in sorted(set(jobs) - set(JOBS))]


def written_skips(files: dict, rows: dict) -> tuple:
    """R341: over the test files given as name -> text, (each test that says "not for" a system, with that system; what is
    wrong with a written skip). The mark that waits for a row is read by windows_wait_faults."""
    marks, out = [], []
    for name, text in files.items():
        todo, tops = [ast.parse(text)], []
        while todo:  # each function that is not inside another, and what stands outside them all
            for x in todo.pop().body:
                (todo if isinstance(x, ast.ClassDef) else tops).append(x)
        for top in tops:
            own = getattr(top, "name", "the file itself")
            for d in getattr(top, "decorator_list", []):
                mark = getattr(getattr(d, "func", None), "id", "")
                if mark == "only_on_windows":  # not run on either of the others, so its row may name neither
                    marks.append((own, "Windows alone"))
                    out += [f"{name}: {own} is marked only on Windows: {x}" for x in
                            (ci_job.not_for_fault(own, s, rows) for s in ("Linux", "macOS")) if x]
                    continue
                if mark == "reads_linux":
                    system = "macOS"
                elif mark == "not_for":
                    system = d.args[0].value if d.args and isinstance(d.args[0], ast.Constant) else None
                else:
                    continue
                if system not in windows_waits.SYSTEMS.values():
                    out.append(f"{name}: {own}: its mark does not write its system out")
                    continue
                marks.append((own, system))
                wrong = ci_job.not_for_fault(own, system, rows)
                if wrong:
                    out.append(f"{name}: {own} is marked not for {system}: {wrong}")
            for x in ast.walk(top):
                if (isinstance(x, (ast.Name, ast.Attribute)) and getattr(x, "attr", getattr(x, "id", ""))
                        in ("skip", "skipIf", "skipUnless", "skipTest", "SkipTest") and own not in NOT_ON_A_JOB):
                    out.append(f"{name}: {own} line {x.lineno}: a skip with no kind: use waits_for_windows or not_for")
    return marks, out


class Hygiene(unittest.TestCase):
    """Public-repository rules that a machine can check."""

    def test_G9_23_text_files_keep_lf_on_every_checkout(self):
        # R241: a checkout by Git for Windows turns LF into CRLF unless the repository says otherwise; the
        # repository says so, and on every checkout (the Windows CI job's too) no text file holds a carriage return
        rules = [x.split() for x in fread(os.path.join(ROOT, ".gitattributes")).splitlines()
                 if x.strip() and not x.lstrip().startswith("#")]
        self.assertIn(["*", "text=auto", "eol=lf"], rules)
        for kind in ("*.png", "*.zip"):
            self.assertIn([kind, "binary"], rules)
        found = []
        for top, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            for name in files:
                path = os.path.join(top, name)
                with open(path, "rb") as f:
                    data = f.read()
                try:
                    data.decode("utf-8")
                except UnicodeDecodeError:
                    continue
                if b"\r" in data:
                    found.append(os.path.relpath(path, ROOT))
        self.assertEqual(found, [], "text files with a carriage return in this checkout")

    def test_no_workflow_of_this_public_repository_asks_for_a_self_hosted_runner(self):
        wf = os.path.join(ROOT, ".github", "workflows")
        for name in sorted(os.listdir(wf)):
            text = fread(os.path.join(wf, name))
            for line in re.findall(r"runs-on:.*", text):
                self.assertNotIn("self-hosted", line, f"{name}: {line.strip()}")
                self.assertRegex(line, r"runs-on:\s*(ubuntu|macos|windows)-", f"{name}: {line.strip()}")
                # The family's rule (2026-11-23): a job names its image; a moved "latest" is a change nobody reviewed.
                self.assertNotIn("latest", line, f"{name}: {line.strip()}")

    def test_G9_25_ci_has_a_python_3_14_leg_and_an_ubuntu_26_04_leg(self):
        # Row R248 (seen 2026-12-03: a fresh Ubuntu 26.04 desktop's python3 is 3.14; CI ran 3.10 to 3.13 on 24.04 only).
        def jobs(text):  # each job of a workflow, by name: the lines from "  name:" to the next job
            body = text.split("\njobs:\n", 1)[1]
            parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", body, flags=re.M)
            return dict(zip(parts[1::2], parts[2::2]))

        def faults(text):
            js, out = jobs(text), []
            m = re.search(r"^\s+python: \[(.*)\]$", js.get("test", ""), re.M)
            pythons = re.findall(r'"([0-9.]+)"', m.group(1)) if m else []
            for want in ("3.10", "3.14"):  # the floor the README names, and the newest a person has
                if want not in pythons:
                    out.append(f"the test job's Pythons are {pythons}: {want} is not among them")
            on = [n for n, b in js.items() if re.search(r"^    runs-on: ubuntu-26\.04\s*$", b, re.M)]
            if len(on) != 1:
                return out + [f"{len(on)} jobs run on ubuntu-26.04, never other than one"]
            b = js[on[0]]
            if "setup-python" in b:
                out.append(f"{on[0]}: sets up its own Python; the image's own python3 is the one a person has")
            if '[ "$py" = /usr/bin/python3 ]' not in b:
                out.append(f"{on[0]}: does not refuse a python3 other than the system's own /usr/bin/python3")
            for line in ('python3 tests/ci_job.py . "$RUNNER_TEMP"\n', "set -o pipefail", "gh --version"):
                if line not in b:
                    out.append(f"{on[0]}: lacks {line!r}")
            return out

        real = fread(os.path.join(ROOT, ".github", "workflows", "tests.yml"))
        self.assertEqual(faults(real), [])
        # Each fault planted on a copy, never the real file.
        for name, old, new, want in (
                ("no 3.14", '"3.13", "3.14"]', '"3.13"]', "3.14 is not among them"),
                ("no 3.10", '"3.10", ', "", "3.10 is not among them"),
                ("26.04 by latest", "runs-on: ubuntu-26.04", "runs-on: ubuntu-latest", "0 jobs run on ubuntu-26.04"),
                ("its own Python", "    runs-on: ubuntu-26.04\n    timeout-minutes: 40\n    steps:\n      - uses: actions/checkout@v4\n",
                 "    runs-on: ubuntu-26.04\n    timeout-minutes: 40\n    steps:\n      - uses: actions/checkout@v4\n"
                 "      - uses: actions/setup-python@v5\n", "sets up its own Python"),
                ("any python3", '[ "$py" = /usr/bin/python3 ]', "true", "/usr/bin/python3"),
                ("python, not python3", 'python3 tests/ci_job.py', 'python tests/ci_job.py', "lacks 'python3 tests/ci_job.py"),
                ("its red not taken", 'python3 tests/ci_job.py . "$RUNNER_TEMP"\n',
                 'python3 tests/ci_job.py . "$RUNNER_TEMP" || true\n', "lacks 'python3 tests/ci_job.py")):
            with self.subTest(name):
                self.assertEqual(real.count(old), 1, name)  # each plant changes one place, the one named
                got = faults(real.replace(old, new))
                self.assertTrue(any(want in g for g in got), (name, got))

    def test_G9_28_ci_runs_the_gate_on_apples_python_on_a_named_macos_image(self):
        # Row R268 (seen 2026-12-10: row R263 promises Apple's python3 3.9.6, and no job of tests.yml ran on a Mac).
        # One job on a macOS image named by its number, with Apple's own /usr/bin/python3 and no setup-python; it
        # prints that Python first, runs the tool as the README runs it to its one line on a Mac (row R299; up to 0.1.4
        # its floor line), runs the gate to its own line, the log's last as it stands (row R339), needs row
        # R263's test to end in ok, and reads Apple's byte-code folder before and after.
        def jobs(text):  # each job of a workflow, by name: the lines from "  name:" to the next job
            body = text.split("\njobs:\n", 1)[1]
            parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", body, flags=re.M)
            return dict(zip(parts[1::2], parts[2::2]))

        steps = (  # in this order, each once
            ("set -o pipefail", "set -o pipefail"),
            ("Apple's Python", "py=/usr/bin/python3"),
            ("the version first", "\"$py\" -c \"import platform, sys; print(sys.executable, sys.version.split()[0], "
                                  "'macOS', platform.mac_ver()[0], 'pycache_prefix', sys.pycache_prefix)\""),
            ("the folder read before", 'list > "$RUNNER_TEMP/home-before.txt"'),
            ("the tool as the README runs it", '"$py" -I scripts/minions.py look example-org/example-repo > "$floor" 2>&1'
                                               ' || rc=$?'),
            ("its exit 2", '[ "$rc" = 2 ] || {'),
            ("its one line", "grep -qxF \"stop this version sets up Linux with systemd, and Windows 11; macOS comes in a later version. "
                             "It set up nothing on this computer. Nothing was changed. What you need: a computer you own, "
                             "running Linux with systemd, or Windows 11\" \"$floor\" || {"),
            ("nothing beside it", "[ \"$(grep -c '' \"$floor\")\" = 1 ] || {"),
            ("the gate", '"$py" tests/test_strand.py -v 2>&1 | tee "$log"'),
            ("the log's last line as it stands", 'last=$(tail -n 1 "$log")'),
            ("the gate's last line", "grep -qE '^gate: (passed|FAILED): [0-9]+ test\\(s\\) of the gate' <<<\"$last\" || {"),
            ("row R263's test", "grep -qE '^test_G9_27_the_gate_runs_on_apples_python_with_nothing_written_under_the_"
                                "home \\(.*\\) \\.\\.\\. ok$' \"$log\" || {"),
            ("row R282's test", "grep -qE '^test_G9_31_a_system_that_refuses_the_new_session_is_said_and_its_file_"
                                "never_counts \\(.*\\) \\.\\.\\. ok$' \"$log\" || {"),
            ("row R283's test", "grep -qE '^test_G9_32_a_gate_stopped_by_hand_or_by_its_own_error_leaves_nothing_of_"
                                "its_test_file \\(.*\\) \\.\\.\\. ok$' \"$log\" || {"),
            ("the red names of a Mac", "red=$(grep 'did not pass' \"$log\" | grep -oE 'test_minions\\.py: test_[A-Za-z0-9_]+'"),
            ("their count and sum", 'now="$(grep -c . <<<"$red" || true) $(shasum -a 256 <<<"$red" | cut -d \' \' -f 1)"'),
            ("one more fails", '[ "$now" = "$known" ] || {'),
            ("the folder read after", 'list > "$RUNNER_TEMP/home-after.txt"'),
            ("nothing new or changed", 'diff "$RUNNER_TEMP/home-before.txt" "$RUNNER_TEMP/home-after.txt" || {'),
        )

        def faults(text):
            js, out = jobs(text), []
            mac = [n for n, b in js.items() if re.search(r"^    runs-on: macos-", b, re.M)]
            if len(mac) != 1:
                return [f"{len(mac)} jobs run on macOS, never other than one"]
            b = js[mac[0]]
            if not re.search(r"^    runs-on: macos-[0-9]+\s*$", b, re.M):
                out.append(f"{mac[0]}: its image is not named by its number")
            if "strategy:" in b:
                out.append(f"{mac[0]}: a matrix; a pull request runs one Mac job")
            if "uses: actions/setup-python" in b:  # the words, not a comment above the next job that names it
                out.append(f"{mac[0]}: sets up its own Python; Apple's own python3 is the one a person has")
            if not re.search(r"""^\s+list\(\) \{ if \[ -d "\$cache" \]; then find "\$cache" -exec stat -f '%m %z %N' \{\} \+"""
                             r""" \| sort; else echo "no \$cache"; fi; \}$""", b, re.M) \
                    or 'cache="$HOME/Library/Caches/com.apple.python"' not in b:
                out.append(f"{mac[0]}: does not list Apple's byte-code folder under the home")
            lines, at = [x.strip() for x in b.splitlines()], -1
            for what, line in steps:  # a line of the job that starts so: "true || ..." in front of it is not one
                hits = [k for k, x in enumerate(lines) if x.startswith(line)]
                if len(hits) != 1:
                    out.append(f"{mac[0]}: {what} is there {len(hits)} times, not once")
                elif hits[0] < at:
                    out.append(f"{mac[0]}: {what} comes too late")
                at = max([at] + hits)
            return out

        def floor_faults(text):  # from 0.1.5: the floor line is read on Linux, on a real Python below the floor
            b = jobs(text).get("python-floor", "")
            return [what for what, line in (
                ("its image", "    runs-on: ubuntu-24.04\n"),
                ("its Python", '          python-version: "3.9"\n'),
                ("a Python that is not 3.9", '\n          [[ "$ver" == 3.9.* ]] || {'),
                ("no systemctl", "\n          command -v systemctl || {"),
                ("the tool as the README runs it", '\n          "$old" -I scripts/minions.py look example-org/example-repo '
                                                   '> "$said" 2>&1 || code=$?\n'),
                ("its exit 2", '\n          [ "$code" -eq 2 ] || {'),
                ("its floor line", '\n          want="' + floor_line + '"\n'),
                ("that line alone", '\n          [ "$(cat "$said")" = "$want" ] || {'),
                ("no state folder", '\n          [ ! -e "$HOME/.minions" ] || { echo "::error::the tool made '),
            ) if b.count(line) != 1]

        # the tool's own words, read from its file: a change there without the job is red here
        src = fread(os.path.join(ROOT, "scripts", "minions.py"))
        body = src[src.index("def python_floor_line("):].split("\n\n\n", 1)[0]
        floor_line = "".join(re.findall(r'f?"([^"]*)"', body)).replace("{PYTHON_FLOOR[0]}.{PYTHON_FLOOR[1]}", "3.10").replace(
            "{v[0]}.{v[1]}.{v[2]}", "$ver")
        self.assertNotIn("{", floor_line)
        real = fread(os.path.join(ROOT, ".github", "workflows", "tests.yml"))
        self.assertEqual(floor_faults(real), [])
        for name, old, new, want in (
                ("no job", "\n  python-floor:\n", "\n  another:\n", "its image"),
                ("a new Python", 'python-version: "3.9"', 'python-version: "3.12"', "its Python"),
                ("any Python taken", '[[ "$ver" == 3.9.* ]] ||', "true ||", "a Python that is not 3.9"),
                ("any exit", '[ "$code" -eq 2 ] ||', "true ||", "its exit 2"),
                ("other words", "This version runs where the system's own", "It runs where the system's own", "its floor line"),
                ("the words not read", '[ "$(cat "$said")" = "$want" ] ||', "true ||", "that line alone"),
                ("a folder made", '|| { echo "::error::the tool made its', '|| true || { echo "::error::the tool made its',
                 "no state folder")):
            with self.subTest(python_floor=name):
                self.assertEqual(real.count(old), 1, name)
                self.assertIn(want, floor_faults(real.replace(old, new)), name)
        self.assertEqual(faults(real), [])
        # Each fault planted on a copy, never the real file.
        gate = '"$py" tests/test_strand.py -v 2>&1 | tee "$log"'
        version = "\"$py\" -c \"import platform, sys; print(sys.executable"
        for name, old, new, want in (
                ("no Mac job", "    runs-on: macos-15\n", "    runs-on: ubuntu-24.04\n", "0 jobs run on macOS"),
                ("by latest", "runs-on: macos-15", "runs-on: macos-latest", "not named by its number"),
                ("a matrix", "    runs-on: macos-15\n", "    runs-on: macos-15\n    strategy:\n      matrix:\n"
                 "        os: [a, b]\n", "a matrix"),
                ("its own Python", "    runs-on: macos-15\n    timeout-minutes: 60\n    steps:\n      - uses: actions/checkout@v4\n",
                 "    runs-on: macos-15\n    timeout-minutes: 60\n    steps:\n      - uses: actions/checkout@v4\n"
                 "      - uses: actions/setup-python@v5\n", "sets up its own Python"),
                ("Homebrew's python3", "py=/usr/bin/python3", "py=$(command -v python3)", "Apple's Python is there 0"),
                ("no version printed", version, "true || " + version, "the version first is there 0"),
                ("no list of the folder", 'cache="$HOME/Library/Caches/com.apple.python"', 'cache="$RUNNER_TEMP/x"',
                 "does not list Apple's byte-code folder"),
                ("the tool without -I", '"$py" -I scripts/minions.py', '"$py" scripts/minions.py',
                 "the tool as the README runs it is there 0"),
                ("any exit", '[ "$rc" = 2 ] || {', '[ "$rc" = "$rc" ] || {', "its exit 2 is there 0"),
                ("no line", "grep -qxF \"stop this version", "true || grep -qxF \"stop this version", "its one line is there 0"),
                ("more than the line", "[ \"$(grep -c '' \"$floor\")\" = 1 ]", "[ 1 = 1 ]", "nothing beside it is there 0"),
                ("the gate with -I", gate, gate.replace('"$py" ', '"$py" -I '), "the gate is there 0"),
                ("no last line", "          grep -qE '^gate: (passed|FAILED)", "          true || grep -qE '^gate: (passed|FAILED)",
                 "the gate's last line is there 0"),
                ("a line set aside to find it", "last=$(tail -n 1 \"$log\")\n          grep -qE",
                 "last=$(grep -v '^not run here: ' \"$log\" | tail -n 1)\n          grep -qE", "the log's last line as it stands is there 0"),
                ("no R263 test", "test_G9_27_the_gate_runs_on_apples_python_with_nothing_written_under_the_home \\(",
                 "test_G9_26 \\(", "row R263's test is there 0"),
                ("no R282 test", "grep -qE '^test_G9_31_", "true || grep -qE '^test_G9_31_", "row R282's test is there 0"),
                ("no R283 test", "grep -qE '^test_G9_32_", "true || grep -qE '^test_G9_32_", "row R283's test is there 0"),
                ("no diff", 'diff "$RUNNER_TEMP/home-before.txt"', 'true || diff "$RUNNER_TEMP/home-before.txt"',
                 "nothing new or changed is there 0"),
                ("no read after", 'list > "$RUNNER_TEMP/home-after.txt"\n', "",
                 "the folder read after is there 0"),
                ("no read before", 'list > "$RUNNER_TEMP/home-before.txt"\n', "",
                 "the folder read before is there 0")):
            with self.subTest(name):
                self.assertEqual(real.count(old), 1, name)  # each plant changes one place, the one named
                got = faults(real.replace(old, new))
                self.assertTrue(any(want in g for g in got), (name, got))
        with self.subTest("an order planted: the folder read after the tool, not before it"):
            before, tool = 'list > "$RUNNER_TEMP/home-before.txt"\n', '"$py" -I scripts/minions.py look'
            moved = real.replace("          " + before, "")
            i = moved.index("          floor=")
            moved = moved[:i] + moved[i:].replace("          cat \"$floor\"\n", "          cat \"$floor\"\n          " + before, 1)
            self.assertEqual(moved.count(before), 1)
            self.assertLess(moved.index(tool), moved.index(before))
            self.assertTrue(any("the tool as the README runs it comes too late" in g for g in faults(moved)), faults(moved))

    def test_G9_29_the_release_place_step_is_read_by_a_macs_own_bash(self):
        # Row R269 (seen 2026-12-10 on a Mac test account, macOS 13.7.8: the gate's tests of the release-place step ran
        # it with bash -c, and the Mac's bash stopped at the step's line 29, syntax error near unexpected token "(";
        # GNU bash 3.2.57 built from source says the same at the same line). Bash before 4.0 cannot read a case inside
        # $( ) whose patterns have no opening parenthesis; a pattern written (D) is read by every bash. The Mac job of
        # tests.yml then needs the three tests that run the step to end in ok on that image's bash, 3.2.
        names = ("test_G9_10_main_carries_install_lines_only_pinned_to_a_released_tag",
                 "test_G9_16_a_gate_reads_a_version_only_where_it_stands_whole",
                 "test_G9_21_a_release_line_differs_from_main_only_in_what_names_its_version")
        gate = '"$py" tests/test_strand.py -v 2>&1 | tee "$log"'

        def faults(text):
            out = []
            for m in re.finditer(r"\$\(\s*case\s(.*?)\besac\s*\)", text, re.S):
                head, _, arms = m.group(1).partition(" in ")
                for arm in (a.strip() for a in arms.split(";;")):
                    if arm and not arm.startswith("("):
                        out.append(f"a case in $( ) on {head.strip()} has a pattern with no opening parenthesis: "
                                   f"{arm.split(')')[0]})")
            lines = [x.strip() for x in text.splitlines()]
            check = [k for k, x in enumerate(lines) if x.startswith("for t in " + " ".join(names) + "; do grep -qE "
                                                                    "\"^$t \\(.*\\) \\.\\.\\. ok$\" \"$log\" || {")]
            ran = [k for k, x in enumerate(lines) if x.startswith(gate)]
            if len(check) != 1:
                out.append(f"the Mac job's check of the three tests is there {len(check)} times, not once")
            elif len(ran) != 1 or check[0] < ran[0]:
                out.append("the Mac job's check of the three tests does not come after the gate")
            return out

        real = fread(os.path.join(ROOT, ".github", "workflows", "tests.yml"))
        self.assertEqual(faults(real), [])
        self.assertEqual(len(re.findall(r"\$\(\s*case\s", real)), 1)  # the one case in $( ) there is today
        arm = 'in (D) echo deleted ;; (A) echo added ;; (*) echo'
        for name, old, new, want in (
                ("D) as before", arm, arm.replace("(D)", "D)"), "no opening parenthesis: D)"),
                ("*) as before", arm, arm.replace("(*)", "*)"), "no opening parenthesis: *)"),
                ("the case over lines", '$(case "$st" in (D)', '$(\n  case "$st" in D)', "no opening parenthesis: D)"),
                ("one test not named", " " + names[2] + "; do", "; do", "is there 0 times"),
                ("the check turned off", "for t in " + names[0], "true || for t in " + names[0], "is there 0 times")):
            with self.subTest(name):
                self.assertEqual(real.count(old), 1, name)
                got = faults(real.replace(old, new))
                self.assertTrue(any(want in g for g in got), (name, got))
        with self.subTest("an order planted: the check before the gate"):
            line = next(x for x in real.splitlines(keepends=True) if x.strip().startswith("for t in " + names[0]))
            moved = real.replace(line, "").replace("          " + gate, line + "          " + gate, 1)
            self.assertEqual(moved.count(line), 1)
            self.assertLess(moved.index(line), moved.index(gate))
            self.assertIn("the Mac job's check of the three tests does not come after the gate", faults(moved))

    def test_a_commits_checks_run_once(self):
        # The family's rule 17 (2026-11-23): on pull requests, and on pushes only to main and the release branch
        # (release-x.y.z), so a pull request's commit, a release-sync-N one too, is not checked twice. Since the
        # family's ruling of 2026-11-27, taken at this workflow's next change: pushes to a trial branch (trial-*) too,
        # so a trial of an exact commit needs no release-like name, and each job names its own time limit.
        wf = os.path.join(ROOT, ".github", "workflows")
        for name in sorted(os.listdir(wf)):
            text = fread(os.path.join(wf, name))
            on = re.search(r"^on:(.*?)(?=^\S)", text, re.M | re.S).group(1)
            self.assertNotRegex(on, r"\[\s*push", name)
            push = re.search(r"^  push:\s*\n\s+branches:\s*\[(.*)\]\s*$", on, re.M)
            self.assertIsNotNone(push, f"{name}: push names its branches")
            self.assertEqual({b.strip().strip('"') for b in push.group(1).split(",")},
                             {"main", "release-[0-9]*", "trial-*"}, name)
            body = text.split("\njobs:\n", 1)[1]
            parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", body, flags=re.M)
            jobs = dict(zip(parts[1::2], parts[2::2]))
            self.assertTrue(jobs, name)
            for job, lines in jobs.items():
                self.assertRegex(lines, r"(?m)^    timeout-minutes: [1-9][0-9]*\s*$", f"{name}: {job} names no time limit")
            # Rule 17 again (11-23): a pull request's newer push cancels its older runs, never on main or a release.
            self.assertIn("group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}", text)
            self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", text)


    @not_for("Windows", "it makes a repository of its own with git, which is not on this computer", when=shutil.which("git") is None)
    def test_G9_10_main_carries_install_lines_only_pinned_to_a_released_tag(self):
        # Rules 15 and 16 (the maintainer's rulings, 2026-11-23): before a release, main's README has no install
        # lines; after it, every clone there names a version tag that exists. Runs the CI step itself, as written.
        url = "https://github.com/TheWindstorm/windstorm-repo-minions"
        cases = [  # (README text, tags on GitHub's copy, passes; None: GitHub's copy could not be read)
            ("No install lines here.\n", [], True),
            (f"`git clone --branch v0.1.0 {url}`\n", [], False),  # the tag does not exist yet
            (f"`git clone --branch v0.1.0 {url}`\n`python3 -I x/minions.py look O/N`\n", ["v0.1.0"], True),
            (f"`git clone {url}`\n", ["v0.1.0"], False),  # hands out main
            (f"`git clone --branch release-0.1.0 {url}`\n", ["v0.1.0"], False),  # a branch moves; main names a tag
            (f"`git clone --branch v0.1.0 {url}`\n`git clone {url}`\n", ["v0.1.0"], False),  # one unpinned
            ("`python3 -I x/minions.py setup O/N`\n", ["v0.1.0"], False),  # an install line with no pinned clone
            (f"`git clone --branch v0.1.0 {url}`\n", None, False),  # rule 6: could not be read is refused, said
        ]
        for readme, tags, ok in cases:
            r = release_place(readme, tags)
            self.assertEqual(r.returncode == 0, ok, f"{readme!r} tags {tags}: {r.stdout}{r.stderr}")
            if tags is None:
                self.assertIn("could not be read", r.stdout)
            elif "--branch v0.1.0" in readme and not tags:
                self.assertIn("not a tag of this repository yet", r.stdout)

    @not_for("Windows", "it makes a repository of its own with git, which is not on this computer", when=shutil.which("git") is None)
    def test_G9_21_a_release_line_differs_from_main_only_in_what_names_its_version(self):
        # Row R223 (the maintainer's ruling of 2026-11-27): the release-place step on a release branch passes a branch
        # whose only differences from main are the README, the changelog, the manifest, the tool's VERSION line and
        # the skill's clone line, each naming the branch's own version; every other difference fails, said. A pull
        # request into a release line is checked as that line, whatever its head is called. Runs the CI step
        # itself, as written, on a made repository with an origin of its own.
        url = "https://github.com/TheWindstorm/windstorm-repo-minions"
        labels = {
            "README.md": f"## Status: 0.1.1, released 2026-12-01\n\n`cd ~ && git clone --branch v0.1.1 {url}`\n",
            "CHANGELOG.md": "# Changelog\n\n## 0.1.1 (2026-12-01)\n\nsecond.\n\n## 0.1.0 (2026-11-26)\n\nfirst.\n",
            "scripts/minions.py": RELEASE_MAIN["scripts/minions.py"].replace('VERSION = "0.1.0"', 'VERSION = "0.1.1"'),
            "skills/repo-minions/SKILL.md": RELEASE_MAIN["skills/repo-minions/SKILL.md"].replace("v0.1.0", "v0.1.1"),
            ".claude-plugin/plugin.json": '{"name": "repo-minions", "version": "0.1.1"}\n',
        }
        tool, skill = labels["scripts/minions.py"], labels["skills/repo-minions/SKILL.md"]
        cases = [  # (what differs from main, passes, words the step says, and how the branch is made)
            ("the labels only", labels, True, "differs from main only in: ", {}),
            ("README and changelog only, as before", {k: labels[k] for k in ("README.md", "CHANGELOG.md")}, True,
             "differs from main only in: ", {}),
            ("a second changed line in the tool", {**labels, "scripts/minions.py": tool.replace("return 0", "return 1")},
             False, "scripts/minions.py differs from main in more than its one version line", {}),
            ("more than the version on the tool's line",
             {**labels, "scripts/minions.py": tool.replace('VERSION = "0.1.1"', 'VERSION = "0.1.1"  # next')},
             False, "is not the tool's VERSION line naming 0.1.1", {}),
            ("another version than the branch's", {**labels, "scripts/minions.py": tool.replace("0.1.1", "0.1.2")},
             False, "is not the tool's VERSION line naming 0.1.1", {}),
            ("the skill's clone naming a branch", {**labels, "skills/repo-minions/SKILL.md":
                                                   skill.replace("--branch v0.1.1", "--branch release-0.1.1")},
             False, "skills/repo-minions/SKILL.md: its one changed line differs", {}),
            ("the skill's line changed in more than the version",
             {**labels, "skills/repo-minions/SKILL.md": skill.replace("home folder", "own folder")},
             False, "skills/repo-minions/SKILL.md: its one changed line differs", {}),
            ("the skill's clone naming no version", {**labels, "skills/repo-minions/SKILL.md":
                                                     skill.replace("--branch v0.1.1", "--branch v@")},
             False, "skills/repo-minions/SKILL.md: its one changed line differs", {}),
            ("a second changed line in the skill",
             {**labels, "skills/repo-minions/SKILL.md": skill.replace("Then look.", "Then look again.")},
             False, "skills/repo-minions/SKILL.md differs from main in more than its one version line", {}),
            ("the README's clone naming the branch",
             {**labels, "README.md": labels["README.md"].replace("--branch v0.1.1", "--branch release-0.1.1")},
             False, "every clone names this version's tag (--branch v0.1.1)", {}),
            ("a third path", {**labels, "tests/x.py": "x = 2\n"}, False, "tests/x.py differs from main", {}),
            ("a mode change", labels, False, "scripts/minions.py changed its mode", {"chmod": "scripts/minions.py"}),
            ("a deleted file", {**labels, "CHANGELOG.md": None}, False, "CHANGELOG.md is deleted", {}),
            ("a renamed file", labels, False, "READ-ME.md is added", {"rename": ("README.md", "READ-ME.md")}),
            ("an added file", {**labels, "docs/new.md": "new\n"}, False, "docs/new.md is added", {}),
            # a pull request into a release line is checked as that line, whatever its head is called
            ("a release-sync-1 head into release-0.1.1, the labels only", labels, True,
             "ok release-0.1.1 differs from main only in: ", {"branch": "release-sync-1", "base": "release-0.1.1"}),
            ("a release-sync-1 head into release-0.1.1 with one code line",
             {**labels, "scripts/minions.py": tool.replace("return 0", "return 1")}, False,
             "scripts/minions.py differs from main in more than its one version line",
             {"branch": "release-sync-1", "base": "release-0.1.1"}),
            ("a head named for nothing into release-0.1.1, the labels only", labels, True,
             "ok release-0.1.1 differs from main only in: ", {"branch": "fix-readme", "base": "release-0.1.1"}),
            ("a branch that names no version", labels, False, "does not name a version",
             {"branch": "release-next"}),
            ("origin not readable, an older copy of main at hand", labels, False, "main could not be read",
             {"origin": False}),
        ]
        for what, changes, ok, words, how in cases:
            if os.name == "nt" and "chmod" in how:
                print(f"not on Windows: {what}: a file there has no mode to change, so no such commit can be made", file=sys.stderr)
                continue
            with self.subTest(what):
                r = release_line(changes, **how)
                out = r.stdout + r.stderr
                self.assertEqual(r.returncode == 0, ok, f"{what}: {out}")
                self.assertIn(words, out, f"{what}: {out}")
                if ok:  # its ok line names every file that differs
                    said = out.split("differs from main only in: ", 1)[1].split()
                    self.assertEqual(sorted(said), sorted(changes), what)

    @not_for("Windows", "it makes a repository of its own with git, which is not on this computer", when=shutil.which("git") is None)
    def test_G9_16_a_gate_reads_a_version_only_where_it_stands_whole(self):
        # Row R194: three places where a gate took a version, or this repository, from part of a word. Each form is
        # planted where that gate reads it: the CI step on main's README, and the reads test_G9_8 makes of the
        # README and the skill (tests/version_places.py, the one place both read through).
        url = "https://github.com/TheWindstorm/windstorm-repo-minions"
        cases = [  # (README text, tags on GitHub's copy, passes)
            # (1) two clones on one line, one unpinned: a count of lines saw one clone, pinned
            (f"`git clone --branch v0.1.0 {url}` or `git clone {url}`\n", ["v0.1.0"], False),
            (f"`git clone --branch v0.1.0 {url}` or `git clone --branch v0.1.0 {url}`\n", ["v0.1.0"], True),
            # (2) another repository whose name starts with this one's is not a pinned clone of this one
            (f"`git clone --branch v0.1.0 {url}-other`\n", ["v0.1.0"], False),
            (f"`git clone --branch v0.1.0 {url}s`\n", ["v0.1.0"], False),
            (f"`git clone --branch v0.1.0 {url}.git`\n", ["v0.1.0"], True),  # this one's own address, with .git
            (f"git clone --branch v0.1.0 {url}\n", ["v0.1.0"], True),  # the address at the line's end
        ]
        for readme, tags, ok in cases:
            r = release_place(readme, tags)
            self.assertEqual(r.returncode == 0, ok, f"{readme!r} tags {tags}: {r.stdout}{r.stderr}")
        vp = version_places
        self.assertEqual(vp.clone_options(f"`git clone --branch v0.1.0 {url}` or `git clone {url}`"),
                         ["--branch v0.1.0", ""])
        for other in (f"{url}-other", f"{url}s", f"{url}.github.io", f"{url}_x"):
            self.assertEqual(vp.clone_options(f"`git clone --branch v0.1.0 {other}`"), [], other)
            self.assertFalse(vp.clones_ours(f"`git clone {other}`"), other)
        for own in (f"`git clone --branch v0.1.0 {url}`", f"`git clone --branch v0.1.0 {url}.git`",
                    f"git clone --branch v0.1.0 {url}", f"(git clone --branch v0.1.0 {url})"):
            self.assertEqual(vp.clone_options(own), ["--branch v0.1.0"], own)
            self.assertTrue(vp.clones_ours(own), own)
            self.assertEqual(vp.clones_not_read(own), [], own)
        # Every clone has three answers, never two (the maintainer's principle, 2026-11-25): this repository whole, read
        # and checked with the letter case of host, owner and name ignored; an address listed in OTHERS; or NOT READ,
        # and the version test fails naming the line. A sentence's closing marks end the address.
        for form in (f"run git clone --branch v0.1.0 {url}.", f"run git clone --branch v0.1.0 {url}. Then look",
                     f"run git clone --branch v0.1.0 {url}.git.", f"run git clone --branch v0.1.0 {url}... then",
                     "`git clone --branch v0.1.0 https://github.com/thewindstorm/windstorm-repo-minions`",
                     "`git clone --branch v0.1.0 https://GITHUB.COM/TheWindstorm/windstorm-repo-minions`",
                     "`git clone --branch v0.1.0 git@github.com:TheWindstorm/windstorm-repo-minions.git`",
                     "`git clone --branch v0.1.0 ssh://git@github.com/TheWindstorm/windstorm-repo-minions`"):
            self.assertEqual(vp.clone_options(form), ["--branch v0.1.0"], form)
            self.assertTrue(vp.clones_ours(form), form)
            self.assertEqual(vp.clones_not_read(form), [], form)
        # two clones on one line with no code span between them are two, never one
        two = f"run git clone --branch v0.1.0 {url} or git clone {url}"
        self.assertEqual(vp.clone_options(two), ["--branch v0.1.0", ""])
        # not this repository whole, not listed: not read, and named by its line, never skipped
        for other in (f"{url}-other", f"{url}s", f"{url}.github.io", f"{url}_x",
                      "https://github.com/TheWindstorm/windstorm-pit-board", "a git clone of it"):
            text = f"`git clone --branch v0.1.0 {other}`" if "://" in other else other
            self.assertEqual(vp.clone_options(text), [], other)
            self.assertEqual(vp.clones_not_read(text), [text], other)  # the line as it stands, named
        # (3) a status heading names this version, never one that only starts with it
        for heading in ("0.1.0-rc1, not released", "0.1.0+local", "0.1.0a", "0.1.01", "0.1.0.1", "0.1.0rc1"):
            self.assertFalse(vp.heading_names(heading, "0.1.0"), heading)
        for heading in ("0.1.0, released 2026-11-27", "0.1.0 (the first release)", "0.1.0"):
            self.assertTrue(vp.heading_names(heading, "0.1.0"), heading)


def release_place(readme, tags):
    """Run the release-place CI step, as written in tests.yml, on main with this README; tags: those on GitHub's copy,
    None when it cannot be read. A tag v0.1.0 is in the checkout in every case: a tag only there must not count."""
    text = fread(os.path.join(ROOT, ".github", "workflows", "tests.yml"))
    job = text[text.index("\n  release-place:"):]
    lines = job.splitlines()
    i = next(n for n, x in enumerate(lines) if x.strip() == "run: |")
    indent = len(lines[i]) - len(lines[i].lstrip()) + 2
    body = []
    for x in lines[i + 1:]:
        if x.strip() and len(x) - len(x.lstrip()) < indent:
            break
        body.append(x[indent:])
    script = "set -e\n" + "\n".join(body) + "\n"  # GitHub runs a step with no shell named as bash -e
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in ("GIT_CONFIG_GLOBAL",
                                                                                     "GIT_CONFIG_NOSYSTEM")}
    env.update(BRANCH="main", BASE_REF="", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "README.md"), "w", encoding="utf-8") as f:
            f.write(readme)
        run = lambda *a: subprocess.run(a, cwd=d, env=env, capture_output=True, text=True, encoding="utf-8")
        run("git", "init", "-q"); run("git", "add", "."); run("git", "commit", "-qm", "r")
        run("git", "tag", "v0.1.0")
        origin = os.path.join(d, "origin.git")
        run("git", "init", "-q", "--bare", origin)
        for tag in tags or []:
            run("git", "push", "-q", origin, f"refs/tags/{tag}")
        run("git", "remote", "add", "origin", origin if tags is not None else os.path.join(d, "gone.git"))
        return run(windows_waits.bash_here(), "-c", script)


RELEASE_MAIN = {  # main's files in the made repository of test_G9_21 (row R223)
    "README.md": "## Status: 0.1.0, released 2026-11-26\n\n"
                 "`cd ~ && git clone --branch v0.1.0 https://github.com/TheWindstorm/windstorm-repo-minions`\n",
    "CHANGELOG.md": "# Changelog\n\n## 0.1.0 (2026-11-26)\n\nfirst.\n",
    "scripts/minions.py": '#!/usr/bin/env python3\n"""the tool"""\nimport os\n\nVERSION = "0.1.0"\n\n\n'
                          "def main():\n    return 0\n",
    "skills/repo-minions/SKILL.md": "---\nname: repo-minions\n---\n\n1. `cd ~ && git clone --branch v0.1.0 "
                                    "https://github.com/TheWindstorm/windstorm-repo-minions`, in the person's home "
                                    "folder.\n2. Then look.\n",
    "tests/x.py": "x = 1\n",
}


def release_line(changes, branch="release-0.1.1", base="", origin=True, chmod=None, rename=None):
    """Run the release-place CI step, as written in tests.yml, on a release branch made from RELEASE_MAIN with these
    changes (a path's new text, or None to delete it); main is on an origin of its own and already fetched once, as
    the checkout leaves it, and with origin False that origin can no longer be read. branch is the pull request's
    head or the pushed branch; base is the pull request's base, empty for a push."""
    text = fread(os.path.join(ROOT, ".github", "workflows", "tests.yml"))
    job = text[text.index("\n  release-place:"):]
    lines = job.splitlines()
    i = next(n for n, x in enumerate(lines) if x.strip() == "run: |")
    indent = len(lines[i]) - len(lines[i].lstrip()) + 2
    body = []
    for x in lines[i + 1:]:
        if x.strip() and len(x) - len(x.lstrip()) < indent:
            break
        body.append(x[indent:])
    script = "set -e\n" + "\n".join(body) + "\n"  # GitHub runs a step with no shell named as bash -e
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in ("GIT_CONFIG_GLOBAL",
                                                                                     "GIT_CONFIG_NOSYSTEM")}
    env.update(BRANCH=branch, BASE_REF=base, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    with tempfile.TemporaryDirectory() as d:
        work = os.path.join(d, "work")
        os.makedirs(work)
        run = lambda *a: subprocess.run(a, cwd=work, env=env, capture_output=True, text=True, encoding="utf-8")

        def put(files):
            for rel, body_text in files.items():
                p = os.path.join(work, rel)
                if body_text is None:
                    os.remove(p)
                    continue
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as f:
                    f.write(body_text)
        run("git", "init", "-q", "-b", "main"); run("git", "config", "core.fileMode", "true")
        put(RELEASE_MAIN)
        run("git", "add", "-A"); run("git", "commit", "-qm", "main")
        origin_dir = os.path.join(d, "origin.git")
        run("git", "init", "-q", "--bare", origin_dir)
        run("git", "push", "-q", origin_dir, "main")
        run("git", "remote", "add", "origin", origin_dir)
        run("git", "fetch", "-q", "origin")  # as the checkout does: a copy of main is at hand before the step
        if not origin:
            run("git", "remote", "set-url", "origin", os.path.join(d, "gone.git"))
        run("git", "checkout", "-qb", branch)
        put(changes)
        if chmod:
            os.chmod(os.path.join(work, chmod), 0o755)
        if rename:
            run("git", "mv", *rename)
        run("git", "add", "-A"); run("git", "commit", "-qm", "labels")
        return run(windows_waits.bash_here(), "-c", script)



def rmtree_whole(path):
    """A tree taken away whole on Windows too: Windows refuses to delete a read-only file (its error 5), and git writes its
    objects read-only. Such a file is made writable and deleted once more; any other refusal is raised as it came."""
    def again(func, name, exc):
        e = exc if isinstance(exc, BaseException) else exc[1]  # onexc gives the exception, onerror (before 3.12) its info
        if not isinstance(e, PermissionError) or func not in (os.unlink, os.remove):
            raise e
        os.chmod(name, stat.S_IREAD | stat.S_IWRITE)
        func(name)
    shutil.rmtree(path, **({"onexc": again} if sys.version_info >= (3, 12) else {"onerror": again}))


def say_the_end(ok: bool, ran: int, where: str) -> None:
    """Row R339: each test not run here, once, and then the gate's own line, the last of its log on every system. Each is
    written out at once, so the two streams of one log keep this order."""
    for line in [*dict.fromkeys(NOT_RUN_HERE), *aside_lines(SET_ASIDE, ci_job.promises(ROOT)[0].values())]:
        print(f"not run here: {line}", file=sys.stderr, flush=True)
    print(f"gate: {'passed' if ok else 'FAILED'}: {ran} test(s) of the gate, {where}", flush=True)


def tearDownModule():
    machine_guard.check()  # rule 17 (R142): a test that reached this machine fails the run


if __name__ == "__main__":
    # R169 (the gate recipe's ninth case): the gate's own last line, written only after its whole run has ended; the
    # CI job is green only with it (and with each file's own "Ran"/"OK" summary), so a run that ends early is red
    prog = unittest.main(exit=False, testRunner=GateRunner)
    result = prog.result
    # R184: the READERS decide what counts, so each must itself pass; one skipped would leave the gate unasked. A run
    # narrowed to tests by name (one CI leg runs a single test of this file) asks only the READERS it was given, and
    # its last line says it was narrowed: no other test file was run for it unless one of those READERS ran them.
    narrowed = bool(prog.testNames) or bool(getattr(prog, "testNamePatterns", None))
    asked = READERS & OWN_GIVEN if narrowed else READERS
    unasked = sorted(asked - OWN_PASSED)
    for name in unasked:
        print(f"gate: {name} did not pass, so no row was asked whether its test passed (R184)", flush=True)
    ok = result.wasSuccessful() and not unasked
    where = (f"narrowed to the tests named, {len(asked)} of the {len(READERS)} row checks among them" if narrowed
             else "every other test file run in its own process to its end")
    say_the_end(ok, result.testsRun, where)
    sys.exit(0 if ok else 1)
