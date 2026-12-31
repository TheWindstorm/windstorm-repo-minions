# Known faults in 0.2.0

What we know to be wrong in this version and what to do about it. None of these loses anything of yours or runs
anything you did not ask for. What can cost you something stands on the release page and in the README's part
"Known limits"; what was never tried stands in the README beside it.

- `move` leaves a job where it is when one of its `runs-on` labels has the letters "gpu" anywhere in it, so a label
  such as `nogpu` is read as asking for a graphics card. The page of the pull request names the job and the label. If
  you want that job here, change its `runs-on` line yourself (row R277, issue #517).
- When the disk is full or this tool's folder cannot be written, `look` ends with "could not write this look down ...;
  setup will ask for a new look". That is not always so: `setup` can still take an older look of the same repository,
  if it is less than an hour old. Make room, then run `look` again before `setup` (row R275, issue #514).
- `uninstall` can list "runners on GitHub for OWNER/REPO" that belong to another computer, and gives no step for them.
  This tool never removes another computer's runner. If it is yours and not needed any more, remove it on GitHub:
  the repository's Settings, Actions, Runners (row R157, issue #316).
- On a very slow or busy computer the line at the start of a Claude Code session can be missing when a read of a file
  hangs and Python alone takes more than 4 seconds to start. `status` has no such limit: ask it (row R389, issue #639).
- On Windows, where a folder `C:\repo-minions` is there that this tool's record does not name, `uninstall OWNER/REPO`
  leaves it as it is and does not say so. `setup` and `uninstall --all` name it. Look in it yourself, and keep or delete
  it as you see fit (row R412).
