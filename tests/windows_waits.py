"""R289: the one mark of a test that waits for Windows support. It stands on the test itself, never as an if inside it,
so a test either runs whole or is skipped by its name, and the reason names the open row of PROMISES.json it waits for.
test_G9_36 reads every mark: when its row is built, a mark still naming it turns the gate red. Off Windows it does
nothing. A skip is "not run here" in the gate, never a pass.

R341: a skip gives one of two kinds of reason, read by tests/ci_job.py: the open row it waits for (waits_for_windows), or
that the test's own row is not about the system it runs on (not_for). Any other reason is a fault, and so is "not for" a
system the row names."""
import os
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
