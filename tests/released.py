"""Rule R385: what the newest release held, kept as a small file, and whether this tree still holds it.

fixtures/released.json has the newest release's rows: each row's id, the test it named, and whether it had a proven line.
A version built on a branch that never got that release would lack its rows, its tests or its proven lines, and no other
test can say so, because the test of a missing cure is missing with it.

After each tag, in the pull request that brings the tag into main:  python3 -I tests/released.py v0.1.6
It reads PROMISES.json as that tag holds it, and writes the file anew. "renamed" (an old test name, and its name now) is
written by hand and kept.
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "fixtures", "released.json")


def held(promises: dict) -> dict:
    return {r["id"]: {"test": r["test"], "proven": bool(r["proven"])} for r in promises["rows"]}


def lost(released: dict, rows: list, tests: set, headings: list) -> list:
    """Every fault in plain words, [] for none. headings: the versions of the changelog, newest first."""
    out, ours, renamed = [], {r["id"]: r for r in rows}, released.get("renamed") or {}
    if not released.get("rows"):
        return ["the list of the newest release's rows is empty, so nothing could be compared"]
    if released.get("version") not in headings[:2]:
        out.append(f"the list is {released.get('version')}'s, and that is not one of the changelog's two newest versions "
                   f"({', '.join(headings[:2])}): make it anew from the newest tag")
    for i, was in released["rows"].items():
        r = ours.get(i)
        if r is None:
            out.append(f"{i}: a row of {released['version']} is not here")
            continue
        now = renamed.get(was["test"], was["test"])
        if was["test"] and now not in tests:
            out.append(f"{i}: its test in {released['version']}, {was['test']}, is not here"
                       + (f", nor is {now}, the name written for it now" if now != was["test"] else ""))
        if was["proven"] and not r["proven"]:
            out.append(f"{i}: it had a proven line in {released['version']} and has none here")
    return out


def main(argv: list) -> int:
    if len(argv) != 1 or not re.fullmatch(r"v\d+\.\d+\.\d+", argv[0]):
        print("usage: python3 -I tests/released.py vX.Y.Z")
        return 2
    r = subprocess.run(["git", "-C", os.path.dirname(HERE), "show", argv[0] + ":PROMISES.json"], capture_output=True)
    if r.returncode:  # a tag that cannot be read is no answer, never "nothing was lost"
        print(f"not written: git could not read PROMISES.json at {argv[0]}: " + r.stderr.decode("utf-8", "replace").strip())
        return 1
    renamed = {}
    if os.path.exists(FILE):
        with open(FILE, encoding="utf-8") as f:
            renamed = json.load(f).get("renamed") or {}
    new = {"version": argv[0][1:], "renamed": renamed, "rows": held(json.loads(r.stdout.decode("utf-8")))}
    with open(FILE, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(new, indent=1) + "\n")
    print(f"written: {len(new['rows'])} rows of {argv[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
