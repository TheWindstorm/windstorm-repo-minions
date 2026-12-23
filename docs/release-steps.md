# Release steps

The road a version takes from its release head to its release page, in order. The maintainer runs each step by hand
and reads each step's own output before the next one. Nothing in this list runs by itself.

1. **The suite with the tag at its head** (row R219), before the tag exists anywhere else. The release line
   carries `.claude-plugin/plugin.json`, naming `windstorm-repo-minions` and version X.Y.Z, so Claude Code's plugin
   list shows the version (row R247); main carries none. CATALOG is the family catalog, read where it is kept, as it
   will stand at the tag: this skill's entry pins vX.Y.Z and COMMIT.

       python3 scripts/tag_head_suite.py vX.Y.Z COMMIT --catalog CATALOG

   It refuses a release line's tree without `--catalog`, and hands CATALOG to every test file; `test_G9_24` reads
   there that the tool's version, the changelog's top heading, the manifest and the catalog's entry name one
   version. It makes a fresh clone of this repository with none of its tags, makes the lightweight tag vX.Y.Z on COMMIT in
   that clone only, and checks the tag out. It then runs every test file to its end, each in its own process, and
   then the gate (`tests/test_strand.py`). Go on only when its last line starts with `ok: the whole suite passed`.
   A line `STOP:` names what failed and the clone it kept to read. Nothing was tagged or pushed.
2. **The tag, lightweight, by hand, pushed alone:**

       git tag vX.Y.Z COMMIT
       git push origin vX.Y.Z

   Read it back: `git ls-remote origin refs/tags/vX.Y.Z` names COMMIT itself. A lightweight tag, because git 2.49 and
   later print "warning: ... is not a commit!" on a clone of an annotated tag (row R317).
3. **The Agent Skills check:** `gh skill publish --dry-run` is the gate. `gh skill publish --tag vX.Y.Z` is not
   used: with gh 2.105.0 it refused a tag that already stood and exited 1 (seen 2026-11-26).
4. **The release page,** made against the standing tag. FILE is this version's section of `CHANGELOG.md`, cut
   whole by a script and checked as one unbroken slice of it:

       gh release create vX.Y.Z --repo TheWindstorm/windstorm-repo-minions --verify-tag --target FULL_COMMIT_SHA \
         --title "vX.Y.Z" --notes-file FILE

   It is not a draft and has no generated notes. Read it back: its tag, its target commit, draft and prerelease both
   false, and the body's sha256 against FILE's.
5. **Main's pin:** `git checkout vX.Y.Z -- README.md CHANGELOG.md` on a branch whose name does not start with
   `release-`, into main by pull request. The pull request's release-place check then reads that every clone line
   names a tag that stands.
6. **The tag into every line, the same day** (row R385): merge vX.Y.Z into main and into each branch a later version is
   built on, and in the same pull request run `python3 -I tests/released.py vX.Y.Z`, which keeps that release's rows,
   their tests and which of them were proven. Before a head is named for a later version, ask
   `git merge-base --is-ancestor vX.Y.Z HEAD`; where the answer is no, `git log --stat HEAD..vX.Y.Z` shows what is
   missing, and anything but the release's own labels is merged first.
