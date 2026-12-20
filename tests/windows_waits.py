"""R289: the one mark of a test that waits for Windows support. It stands on the test itself, never as an if inside it,
so a test either runs whole or is skipped by its name, and the reason names the open row of PROMISES.json it waits for.
test_G9_36 reads every mark: when its row is built, a mark still naming it turns the gate red. Off Windows it does
nothing. A skip is "not run here" in the gate, never a pass.

R341: a skip gives one of two kinds of reason, read by tests/ci_job.py: the open row it waits for (waits_for_windows), or
that the test's own row is not about the system it runs on (not_for). Any other reason is a fault, and so is "not for" a
system the row names."""
import os
import shutil
import sys
import unittest

SYSTEMS = {"linux": "Linux", "darwin": "macOS", "win32": "Windows"}

UNTIL = "0.2.0"  # the version the tool itself names for Windows (WINDOWS_PLANNED); test_G9_36 holds the two together


def waits_for_windows(row: str):
    return unittest.skipIf(os.name == "nt", f"not on Windows until {UNTIL}: row {row}")


def system_here() -> str:
    return SYSTEMS.get(sys.platform, sys.platform)


def not_for(system: str, why: str, when: bool = True):
    """R341: the mark of a test whose row is not about `system`; `when` narrows it to a computer without a program."""
    return unittest.skipIf(system_here() == system and when, f"not for {system}: {why}")


def hold_to_denies():
    """An administrator's token over ssh has the rights to back up and restore switched on (seen 2026-12-16 on a Windows 11
    machine), and with them Windows lists and writes a folder past a list that refuses everyone. A test that plants such a
    refusal then reads nothing of what the tool does there. They are switched off here, in this process's own token, which
    its children take over; nothing of the account is changed. Off Windows, and where a token has neither, nothing is done."""
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    class OneRight(ctypes.Structure):  # TOKEN_PRIVILEGES with one entry
        _fields_ = [("count", wintypes.DWORD), ("low", wintypes.DWORD), ("high", wintypes.LONG), ("state", wintypes.DWORD)]
    k, a = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("advapi32", use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    token = wintypes.HANDLE()
    if not a.OpenProcessToken(wintypes.HANDLE(k.GetCurrentProcess()), 0x28, ctypes.byref(token)):  # to read and to adjust it
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        for name in ("SeBackupPrivilege", "SeRestorePrivilege"):
            one = OneRight(1, 0, 0, 0)  # state 0: switched off
            if not a.LookupPrivilegeValueW(None, name, ctypes.byref(one, OneRight.low.offset)):
                raise ctypes.WinError(ctypes.get_last_error())
            if not a.AdjustTokenPrivileges(token, False, ctypes.byref(one), 0, None, None):
                raise ctypes.WinError(ctypes.get_last_error())
    finally:
        k.CloseHandle(token)


ONLY = "only on Windows: "  # a test of Windows' own behavior; elsewhere "not run here", never a pass and never missing


def only_on_windows(why: str, when: bool = True):
    """A test of what Windows itself does (a refusal, a command of its own), which no other system can show. Off
    Windows it is skipped by its name with this reason, and the plan's check sets it aside there by the reason's first
    words: on Windows it runs, and the Windows leg's own report is where it passes or fails. Its reason is the second kind
    (not_for), so its row must open with "On Windows"; `when` narrows it to a computer without a program."""
    return unittest.skipIf(os.name != "nt" and when, f"not for {system_here()}: {ONLY}{why}")


def set_aside(reason: str) -> bool:
    """Whether a skip's reason is the one only_on_windows gives on this system."""
    return reason.startswith(f"not for {system_here()}: {ONLY}")


def git_bash(git=None, system=None, windows=None):
    """R288: the bash the tests start. Off Windows, the one on the PATH. On Windows, Git's own, found from the folder of the
    git the tests use and never by a search for the name: Windows looks in its own folders before the PATH, and where WSL
    is there its bash.exe in System32 starts Linux instead. None where that Git has no bash (MinGit has none), and None
    for anything under Windows' own folder."""
    if (system or os.name) != "nt":
        return shutil.which("bash")
    git = git or shutil.which("git")
    if not git:
        return None
    windows = os.path.normcase(os.path.realpath(windows or os.environ.get("SystemRoot") or "C:\\Windows"))
    here = os.path.dirname(os.path.realpath(git))
    for _ in range(3):  # Git's cmd, bin, or mingw64\bin folder, then its root
        for rel in (("bin", "bash.exe"), ("usr", "bin", "bash.exe")):
            found = os.path.realpath(os.path.join(here, *rel))
            if os.path.isfile(found) and not os.path.normcase(found).startswith(windows + os.sep):
                return found
        here = os.path.dirname(here)
    return None


def bash_here():
    """R288: git_bash(), or a stop that says why: a test never starts a bash found by a search on Windows."""
    found = git_bash()
    if not found:
        raise AssertionError("no bash of Git's own here, and a bash found by a search on Windows may be WSL's (R288)")
    return found
