"""R289: the one mark of a test that waits for Windows support. It stands on the test itself, never as an if inside it,
so a test either runs whole or is skipped by its name, and the reason names the open row of PROMISES.json it waits for.
test_G9_36 reads every mark: when its row is built, a mark still naming it turns the gate red. Off Windows it does
nothing. A skip is "not run here" in the gate, never a pass."""
import os
import unittest

UNTIL = "0.2.0"  # the version the tool itself names for Windows (WINDOWS_PLANNED); test_G9_36 holds the two together


def waits_for_windows(row: str):
    return unittest.skipIf(os.name == "nt", f"not on Windows until {UNTIL}: row {row}")


ONLY = "only on Windows: "  # a test of Windows' own behavior; elsewhere "not run here", never a pass and never missing


def only_on_windows(why: str):
    """A test of what Windows itself does (a refusal, a command of its own), which no other system can show. Off
    Windows it is skipped by its name with this reason, and the plan's check sets it aside there by the reason's first
    words: on Windows it runs, and the Windows leg's own report is where it passes or fails."""
    return unittest.skipIf(os.name != "nt", ONLY + why)
