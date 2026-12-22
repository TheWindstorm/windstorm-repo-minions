# The hold file, form 1 (contract for every Windstorm skill)
Owner: Windstorm Pitboard. 2026-12-22. The alarm program that reads these files comes with Pit Board 0.1.7; skills may write them before that.

**What it is.** When a skill's program cannot do its work and only a person can end that, it leaves one small file. A plain program on a timer
reads the files and tells the person. No agent and no tokens are needed on either side.

**Where.** `~/.windstorm/holds/` on Linux, macOS and Windows (`%USERPROFILE%\.windstorm\holds\`), the user's own. On Linux and macOS: mode 700,
files 600. On Windows no mode is asked for: the folder keeps the access list it gets from the user's own profile.
It is not in Claude's folder, because one person can have several of those. Tests set `WINDSTORM_HOME`.
**Name.** `<skill>.<id>.json`; both of small letters, digits and dashes. The id is the same at every run for the same hold. A hold about one
session has its own file, and its id ends in the first eight signs of the session's id. The id is never shown; put no session name in it.
**Form.** One JSON object on ONE line, ASCII only (other letters as \u escapes), a line feed at the end, 8 KB at most.

| Field | What it holds |
|---|---|
| form, kind | 1, and "hold" |
| skill, version, id | who wrote it |
| scope | "session": about one session. "machine": about the whole machine, everything on it waits. "other": neither (a copy that does not sync) |
| session | the session's whole id when scope is "session", else null. This is how a panel joins the hold to its session |
| since | when the wait began, UTC `2026-12-22T14:30:00Z`. Never moved by a later run |
| stamped | when the writer last looked, UTC. Moved at every run while the hold lasts |
| every_s | how often the writer runs, in seconds |
| count | how many things wait: 1 for a session, the number of sessions held for a machine |
| cause | plain words, 120 characters at most. May show on a locked screen: no project, session, person or machine name |
| step | the ONE next step for the person, 160 at most, the same limit on names |
| detail | names and particulars, 20 lines at most. Shown only on the page and in a terminal, never in a notice |
| tell_after_h | hours before the person is told; 24 unless there is a reason |
| ends | scope "machine": when it ends, UTC and still to come; never left out. A writer that cannot know the end gives the hour at which it will look again and decide anew. Else null |

**The second file, `<skill>.ran.json`** (kind "ran"; skill, version, stamped, every_s): written at the end of every whole run, also when nothing waits.
Without it, a helper that has died looks the same as a helper with nothing to say.

**Who writes, who removes**
1. Only the skill named in the file writes it. It writes a temporary file beside it and renames it, so no reader sees half a file.
2. The writer removes the file in the same run in which it sees the hold is over. Not sure, or not read: it leaves the file and does not stamp it.
3. The skill's uninstall removes its own files, "ran" too, and no other skill's.
4. The alarm program never writes, moves or deletes a hold. "Later", said by the person, is kept in the alarm's own file.

**How a reader takes it**
- `stamped` older than 3 times `every_s` (at least 1 hour), seen at two reads in a row (a computer may have slept): it says "the program that wrote this
  has not run since ...", never "still waiting". The same for a "ran" file.
- No folder: nothing was ever written. A folder or a file that cannot be read, or a time in the future: "could not be read", with its name. Never "all is well".
- Scope "machine" with no `ends`, or with one already past: it says that as it is ("a hold on the whole computer that names no end", "... that should
  have ended at ..."), never "still waiting" alone.
- A `form` higher than it knows: it shows cause and step if they are there, and says that a newer Windstorm wrote it. Unknown fields are passed over.
- Only names that end in `.json` count. A notice puts holds of the same skill and cause together and says their number: never one notice for each session.
- More than one program may read (the alarm, a dashboard's panel). None of them writes here.

**Read in one command** (one line for each file):
- Linux, macOS: `cat ~/.windstorm/holds/*.json`
- Windows PowerShell: `Get-Content "$HOME\.windstorm\holds\*.json"`

**The writer's code:** `hold.py` beside this page: `hold(...)`, `end(...)`, `ran(...)`. Copy it byte for byte and hold it with a test.

**Examples.** One session: `pit-stop.limit-screen-02a2cd10.json`, scope "session", its id in `session`, count 1, cause "A session is not updated: its account's limit
screen is open", step "Open that session and choose what to do at the limit screen", the session's name in `detail`.
A whole machine: `pit-stop.load.json`, scope "machine", session null, count 60, cause "No session is updated: the computer is under heavy load", `ends` set.
