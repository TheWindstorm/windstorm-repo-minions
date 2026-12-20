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


ELEVATED = "an elevated token passes this deny; not read here"  # a planted refusal this token is not held by


def admins_live():
    """True where the Administrators group is live in this process's own token (an elevated one). False off Windows, and
    where the group is there only to deny (a terminal without those rights, or runas /trustlevel:0x20000), which a list
    of the groups or the token's level alone would still call an administrator's."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    sid, size = ctypes.create_string_buffer(68), wintypes.DWORD(68)
    if not advapi.CreateWellKnownSid(26, None, sid, ctypes.byref(size)):  # 26: WinBuiltinAdministratorsSid
        raise ctypes.WinError(ctypes.get_last_error())
    member = wintypes.BOOL()
    if not advapi.CheckTokenMembership(None, sid, ctypes.byref(member)):
        raise ctypes.WinError(ctypes.get_last_error())
    return bool(member.value)


ONLY = "only on Windows: "  # a test of Windows' own behavior; elsewhere "not run here", never a pass and never missing


def only_on_windows(why: str):
    """A test of what Windows itself does (a refusal, a command of its own), which no other system can show. Off
    Windows it is skipped by its name with this reason, and the plan's check sets it aside there by the reason's first
    words: on Windows it runs, and the Windows leg's own report is where it passes or fails."""
    return unittest.skipIf(os.name != "nt", ONLY + why)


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
