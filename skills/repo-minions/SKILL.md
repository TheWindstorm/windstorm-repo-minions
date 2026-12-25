---
name: repo-minions
description: 'Windstorm Repo Minions: your own computers do your repo''s chores. It sets up a GitHub Actions runner on a computer the person owns, for one private repository, moves the jobs that computer can take onto it through a pull request the person merges, and keeps it ready and watched, and on Linux capped, so the computer stays theirs. Use when the user says "repo minions", "minions look", "minions setup", "minions status", "minions drain" or "minions resume"; asks to run their GitHub Actions jobs on their own computer, laptop or server; wants a self-hosted runner set up, checked, held or uninstalled for a private repository; or asks why a job on their own runner is waiting, was cut or stopped. Linux with systemd, or Windows 11 (x64), in this version. Never for a public repository.'
license: Apache-2.0
---

# Windstorm Repo Minions

A minion is a computer the person owns that takes jobs for one of their private GitHub repositories. This skill sets
one up, moves the jobs it can take, and keeps it ready, while the computer stays the person's: the jobs run as a
user of their own with no admin rights, inside processor and memory limits, and never on a public repository.

The whole tool is one script: `scripts/minions.py`, two levels above this skill's base directory
(`../../scripts/minions.py` from there). It uses only the Python standard library and the GitHub CLI (`gh`). On Linux,
run it with `python3 -I`. On Windows every command of the tool runs too. Run it there, in PowerShell, with the Python this
computer has. It may answer to `python` or to `py`, and where one of the two is missing the other can still work, so ask
in this order, and give the script by its full path:

1. `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; python -I -V` (in Git Bash, which Claude Code's Bash tool runs
   there, `cd ~; export PYTHON_MANAGER_AUTOMATIC_INSTALL=0; python -I -V`). If that prints Python 3.10 or newer, run every
   command with `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; python -I` in place of `python3 -I` (in Git Bash,
   `cd ~; export PYTHON_MANAGER_AUTOMATIC_INSTALL=0; python -I`); `--version` after the script prints the version.
2. If it prints anything else, the same with `py`:
   `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; py -3 -I -V` (in Git Bash,
   `cd ~; export PYTHON_MANAGER_AUTOMATIC_INSTALL=0; py -3 -I -V`), and if that prints Python 3.10 or newer,
   `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; py -3 -I` (in Git Bash, `cd ~; export PYTHON_MANAGER_AUTOMATIC_INSTALL=0; py -3 -I`).
3. Only if neither of the two gives you such a Python, there is none here that this tool can use, and installing one is
   the person's step: the install manager from python.org, then `cd ~; py install default` in their own PowerShell; then
   start again at 1.

The variable is set so that Python's install manager installs no Python just to run the tool. Type these lines in PowerShell, as given: each starts with `cd ~`, because the Command Prompt looks for
`py` in the folder it is in before anywhere else, so in a folder somebody else wrote it could start their program in
place of Python. These lines are for PowerShell. In
Command Prompt, open PowerShell before typing them (type powershell and press Enter). A `python3` line typed on Windows,
with its file missing or with no file at all, can make Python's install manager
install a Python by itself (seen on Windows 11).

What a person may see where a name has no Python behind it: `python` and `python3` either reach the Microsoft Store's stand-in,
which prints "Python was not found" and runs nothing (seen at a Windows 11 desktop), or are not recognized at all
(seen at another Windows 11 desktop); python.org's installer, with its defaults, puts `py` on the path and leaves
`python` off it. With the Python install manager (python.org's download for Windows today) and no Python installed
through it, the `py` line stops with "No runtimes are installed" (seen on Windows 11 over ssh), and where there
is no `py` at all, PowerShell and the Command Prompt say "'py' is not recognized" (seen on Windows 11 over ssh);
a Python can still be there under the name `python` (seen on Windows 11).

If the script is not there, this skill was installed
without its plugin: read step 0 under "Before setup", then get it. On Windows, Git for
Windows from https://git-scm.com, where it is not there yet, and a new terminal come before the lines, and are the
person's step. The lines are
`cd ~` and then `git clone --branch v0.1.6 https://github.com/TheWindstorm/windstorm-repo-minions`, two lines, in the
person's home folder. If `git` is not installed (a stock Debian has none), installing it is the person's step, like any `need you`:
ask them to run `sudo apt update && sudo apt install git` (Debian, Ubuntu) in their own terminal. On Windows, PowerShell
says of a Git it does not find: "The term 'git' is not recognized as the name of a cmdlet, function, script file, or operable
program" (PowerShell 7 says it in almost the same words). Where the folder `C:\Program Files\Git\cmd` is there, run
`$env:Path += ';C:\Program Files\Git\cmd'` and the line again in the same window; where it is not, installing Git for Windows
from git-scm.com, and then a new terminal, is the person's step. Nothing that `setup`
installs runs from the clone, but `status` and `uninstall` are run from it later, and a clone under `/tmp` is gone
after a restart.

## The order, always the same

Run the steps in this order. Do not skip one, and do not start the next while the last ended on `stop`,
`need you` or `waiting`.
In every step here, OWNER/REPO stands for the repository's name (owner/name): write the person's repository
there, as one word. The tool refuses OWNER/REPO itself, so a step run as written here ends in the tool's own refusal.

1. **look**: `minions.py look OWNER/REPO`, then, with the person's yes, `minions.py look OWNER/REPO --start-test`.
2. **tell**: paste look's `tell the person` lines to the person as one block, all of them, as printed (see
   "Before setup" below).
3. **setup**: the person's own step, in their own terminal. Run `minions.py setup OWNER/REPO`: from your shell it
   changes nothing and prints the one command for the person; pass that command on exactly as printed. In their own
   terminal it shows them what they must read before anything changes, and goes on only when they press Enter.
4. **move**: `minions.py move OWNER/REPO`.
5. **verify**: after the person merged, `minions.py move OWNER/REPO --verify`.
6. **status**: `minions.py status OWNER/REPO`, whenever the person asks how it is doing. Its last line is the outcome:
   GREEN, HELD, RED with why, or could not be read. Begin with that line when you tell the person. HELD: say what ends the hold.
   Never call HELD or "could not be read" well.

To pause it: `minions.py drain OWNER/REPO` holds the runner and waits until no job runs (nothing is cut);
`minions.py resume OWNER/REPO` lets jobs land again. Before a restart or an update of the computer, drain before anything else.

## What the tool prints

Every line starts with one of six kinds, or is the head or foot line of a block (`-----`), or is a command. A
command stands alone on the line after the line that names it ("the command below"; where it names more than one,
each is numbered in order, as in "the second command below"), as many as that line names, and nothing else is on it. When you give the person a
command, give it the same way: on a line of its own, exactly as printed, never inside a sentence. A line that says
"shown changed" held a name someone else chose (a workflow file, a job, another program's words): say that it was
changed, as the line does. A line that says a command is "not given here" because it "cannot be typed on one
line" gives no command on purpose: a name it would carry holds a line break, a character a terminal acts on,
or one that cannot be seen.
Never build that command yourself; give the person the step the line names (for a workflow file, renaming it on
GitHub). Read the line, then say it to the person in plain words; quote
the tool's own numbers and names, never your own. When you give the tool's words as its words, give them exactly
as printed: add nothing inside them (no other time zone, no conversion, no comment). Your own explanation is
never presented as the tool's.

| Line | Means | You do |
|---|---|---|
| `ok` | done and read back | go on |
| `warn` | done, but something to know | tell the person, then go on |
| `stop` | nothing more was done | tell the person why and what the line says to do; do not go on |
| `need you` | a step that is the person's | ask the person to do it; wait for them |
| `waiting` | not done yet: the tool is waiting for something, with a deadline | see "Waiting" below |
| `tell the person N of M` | words the person must hear | paste the whole block, 1 of M to M of M, as printed, before the next step |
| `-----` | the head and the foot of a `tell the person` block | paste every line between them whole and word for word, numbers included; your own words come only after the foot |

The exit code is the worst line's:

| Exit | Means |
|---|---|
| 0 | every line `ok`, `warn` or `tell the person` |
| 2 | a `stop` line |
| 3 | a `need you` line and no `stop` (also the start test's yes, which comes before the other lines) |
| 4 | a `waiting` line and neither of those |
| 5 | `status` only: its last line, the outcome, says RED: a job for this computer is not taken, and why |
| 6 | `status` only: the outcome could not be read; never tell the person that all is well |
| 1 | the tool itself failed; its `stop` line names the error and the last step it wrote down |
| 64 | the command was typed wrong |
| 130 | the person interrupted it; the journal says which step it was on |

Exit 0 is not "all well": a read that failed is a `warn` line, never a `stop`, and doctor names each such read under
"Not read" in its last line (or, where the tool's own folder was not read, says so there, with the next step). Read the
lines, not the exit code alone.

## Waiting

`waiting` is not done. Never tell the person it worked while the last line is `waiting`.
Tell them what is being waited for, that nothing is broken, and when the wait ends: the line carries its own
deadline. Then run the command the line names, at that time or when the person asks. For example: "GitHub has not
shown the runner online yet. Nothing is broken; it is waiting until 4:40 PM EST. I will check again then."
Every time in a printed line is on this computer's clock, with its zone: pass it on as printed.
A waiting `move --verify` starts no run, and neither do you: where its line says the person can start the workflow
on its Actions page, pass that on as theirs.

## The person's steps

These are theirs. Never do them for the person, never type a password, never press Agree or Accept on a
terms or consent screen.

A step that is the person's is never done another way. If a `need you` line names a command, ask the person to
run it. If you cannot do what a line says, or the command fails, tell the person what it printed and ask; never
find another route (a download instead of the named install, another package source, another login, another
folder).

- **Installing Python.** When the person says "install Python for Repo Minions" (the line at a session's start names
  those words where it found no Python 3 it can run), check with the line above for this system, then name the step;
  you never run it. Windows: the Python install manager from https://www.python.org/downloads/windows/, then
  `cd ~; py install default` in their own PowerShell. macOS: the installer from https://www.python.org/downloads/macos/.
  Debian, Ubuntu: `sudo apt update && sudo apt install python3`. Then ask them to start a new session: a running one
  can keep the list of places it looks in from before the install.
- **Logging in to GitHub.** If look says `need you: log in to GitHub`, ask the person to run `gh auth login` in
  their own terminal. The tool acts only as the login gh saved for github.com; a token or host exported in the
  shell (`GH_TOKEN`, `GH_HOST`) is named and not used, because the watch runs without that shell. Never export one
  to get past this line.
- **The admin password, once.** Setup needs this computer's admin password one time, to make the runner's own
  user and its boot service. Say: "Setup will ask for this computer's admin password once. Please type it where
  sudo asks, in your own terminal. I never see it." Run setup in that same terminal: the permission belongs to one
  terminal, and another one asks again.
- **A yes beside something live.** If setup says `need you: this computer serves something live`, say what it
  names (ports open to the network, containers) and that jobs here would share its processors, memory and disk.
  Ask whether to use another computer or to run jobs here anyway. Only on their yes in words, run
  `setup OWNER/REPO --beside-live-too`.
- **A yes to updates.** Where `status` or setup says that updates of this skill are off, ask whether Claude Code may
  update it by itself. Say that the switch counts for every plugin from the same catalog. Only on their yes in words,
  give them the setup command with `--updates-on` at its end: it writes that one word in their Claude Code settings,
  after a copy, and `uninstall --all` switches updates off again, as they were before setup, unless another plugin from that
  catalog is installed then: the switch stays on, and it says so. Where Claude Code had copied the word into its own
  list, uninstall leaves `"autoUpdate": false` in their settings, and says why. Never write it yourself. Without the
  yes, change nothing.
- **The start test's yes.** Before `--start-test`, say what it does, in look's own words: one temporary branch
  with one workflow file, a job that runs on no machine; the branch is deleted when the test ends, and its run too
  once GitHub has made it; a run GitHub makes later can stay, waiting for a machine that never comes, until GitHub
  ends it on its own.
  Where look says "no runs to read", say what the test is good for there too: until a repository has had a run, GitHub
  was seen to offer no runner to download, and setup stops; this one small run ends that.
  Run it only after the person says yes.
- **A start test's run left behind.** If look names a run of an earlier start test still on the repository, say
  what it names (the run, its branch, when GitHub made it, its state) and that the delete touches nothing else (a
  run that still waits is cancelled, then deleted). Run `look OWNER/REPO --delete-start-test-runs` only after the
  person says yes.
- **Merging the move pull request.** The tool never merges. Say: "I opened pull request #N. Please read it and
  merge it yourself when you are happy with it."
- **A publishing job.** A job that publishes or deploys (a release, a package upload, a deploy) is left where it
  is. Moving one needs the person's word for that one job: `move OWNER/REPO --include-job=FILE:JOB`, with the
  workflow file and the job as the move pull request names them.
  Ask them by name of the job, one at a time.

## Before setup

0. If your person reaches you through OpenClaw, Hermes or any other gateway or chat app, and not by typing into
   Claude Code itself, STOP: install nothing, change nothing, and tell your person one exact sentence:
   "Windstorm Repo Minions is built for Claude Code and has not been tried in an agent that its person reaches through OpenClaw, Hermes or another chat gateway. Nothing was installed and nothing was changed."
   This step is for installing and for setup only. `status`, the other reads and `uninstall` go on as written here.

look's last lines are `tell the person` lines between a head and a foot line that begin with `-----`, numbered `tell the person 1 of N:` to `N of N:` (5 on most
computers, 6 on a laptop). Paste them to the person as they are, as one block, all of them, numbers included: never
shortened, merged, reworded or left out. Add your own words only after the block, never inside it. Then wait for
their go before setup. These are what they carry; if one is missing, say it in these words:

- **What a job can reach.** Name what look listed: the secrets a job can read (names only) and what already runs
  on this computer. Then say: "Anyone who can push to this repository can run code on this computer."
- **The limits.** Read look's limits line to the person word for word. It sounds like "at most half of this
  computer's processors and 60 % of its memory", with the real numbers. The one way to change them is
  `setup OWNER/REPO --limits PROCESSORS,PERCENT`, with the number of processors and the
  percent of memory in their places. If look says the memory share is too small for a job,
  give the person its way out and what that costs their own work, as the line says. On a computer with one
  processor the line says "1 of 1" and that everything else there will be slow while a job runs: read that too,
  and let the person decide.
- **One repository.** "This version serves one repository per computer."
- **Storage.** "Artifact and cache storage count the same whichever computer ran the job."

## Before the jobs move

`move` ends with its own numbered `tell the person` block, just before it asks the person to merge. Paste it the
same way, whole, before you ask for the merge. Each line is said where it matters, not all at the start. It carries:

- **Waiting checks.** "While this computer is off, asleep or held, your checks wait, and GitHub cancels a check
  that has waited 24 hours."
- **Restarts and sleep.** "A restart of this computer cancels the job running on it, a short sleep only delays it,
  and a sleep of more than about 10 minutes fails it on GitHub, which `status` names as cut, not as your test
  failing; while a job runs, this computer does not fall asleep by itself, but a sleep you ask for, the lid or a low
  battery still puts it to sleep, about N seconds later." Give the delay move's numbered block names for this
  computer, not a number of your own. The tool takes two locks during a job: one that holds only the computer's own
  idle sleep, and one that puts off a requested sleep by the short delay the system allows. It never holds the lid
  switch, the power or sleep keys, a shutdown, or a sleep someone asks for.
- **A job's tools.** "A job here has only the tools installed on this computer: a job that stops with "command not
  found" needs that tool installed here."

The same lines open the move pull request's own description, so the person reads them again on the page where they
decide to merge.

When `status` names a job this computer's memory limit stopped, it ends with one `tell the person` line: paste it.
## Cost

Say the block's cost line word for word: what GitHub charges is GitHub's to say, with the page's address. If look
printed "I could not read GitHub's rule today", say: "I could not read GitHub's page today." Never add a price, an
amount, a promise that something costs nothing, or that the person spends less: the tool did not read that.

## Safety rules

- **Private repositories only.** The tool refuses a repository that is not private, and stops its runner if
  a repository becomes public. Never set up a runner for a public repository by any other way: anyone could
  run code on the person's computer through a pull request.
- **The tool never merges.** It opens pull requests; the person merges them.
- **No token on a command line.** Tokens go from the GitHub CLI to the runner on standard input, never as an
  argument, never on the screen, never in a file another user can read. Do not paste a token into a command.
- **Other people's things.** On a computer other people also use, the tool counts their containers and runners
  and never names them. Say the counts; never go looking.
- **The person's own other things.** look counts the person's own containers and other runner services and does
  not name them (their names may be the person's projects). Run `look OWNER/REPO --show-names` only when the
  person asks to see them.
- **The person's keys and logins.** Do not look into the person's keys, their `~/.ssh` folder, git's saved
  logins or any other saved login. Reach GitHub only as the tool does: through the GitHub CLI and its own login.
- **The person's home.** In the person's home folder this skill uses only these: the clone
  (`~/windstorm-repo-minions`), the GitHub CLI's own login (`~/.config/gh`, written by the person's `gh auth login`),
  the tool's notes (`~/.minions`), the person's record (`~/repo-minions-record`, after uninstall, or when setup kept a
  runner's settings file for them), and, where it is a plugin, a note of which line each session has had, in the folder
  Claude Code gives the plugin for its data. Only on their yes to updates
  (`setup --updates-on`) it writes one word in their Claude Code settings; `uninstall --all` takes it back, or leaves it as said
  above under "A yes to updates". It changes no other file of theirs; neither do you. It
  reads Claude Code's own settings and its lists of plugins and catalogs, to say whether the skill is still installed
  there and whether its updates are on. Installing
  the plugin is Claude Code's own act: it writes only Claude Code's plugin places. The skill itself makes nothing until the person asks for runners to be set up.
- **What uninstall kept.** Never delete, and never offer to delete, what an uninstall kept (the person's record of
  what this tool did), unless the person asks for it in their own words in this conversation.
- **Merge rules.** Never tell the person that required checks or branch protection hold their merges unless look
  printed that it read them.
- **Nothing is cut.** Every stop, restart and removal drains before it acts. If the person wants the computer back now,
  `drain` and wait for its `ok`.

## Problems

| The person says | Do |
|---|---|
| "My job is waiting" | `status`; read its lines; if the runner is held, `resume` |
| "My test failed on my computer" | `status`; it names a job cut by a restart or stopped by this computer's memory limit; otherwise it is the job's own result |
| "I need my computer now" | `drain`, wait for its `ok` |
| "Something is wrong with it", or a command was cut part-way | `doctor OWNER/REPO`, in the person's own terminal: it reads back every promise of the install, names each one not kept with its next step, and finishes or undoes a step that was cut |
| A command stops on "could not read" this tool's record (`~/.minions/minions.json`) | Nothing was changed. When its second copy reads, the stop prints `restore`: run it as printed; it keeps the file that could not be read beside the record under a dated name, never deleted, and puts the copy in its place; then run the command that stopped again. Pass on what the stop says about the copy's time. When no copy reads, there is no step in the tool: pass on the stop's words, which name the README's list of what the tool makes and where GitHub lists the runners; never write or delete the record yourself |
| A command says "this tool's record is held by" another of its commands | That command is still running (often a `setup`, `drain` or `uninstall` in another terminal, or the watch's pass). Let it end, or end it in the terminal where it runs, then run the same command again. Never delete `~/.minions/minions.lock`: nothing is kept in it, and the lock is let go by itself when its command ends |
| A command says it kept a runner's `.env` in the person's record | Those are lines the person (or someone) added to the runner's settings file; the tool kept them, readable by the person's account and this computer's administrators, and deleted nothing of them. Pass on the file's name and its line count; never print, copy or delete the kept file yourself: it is the person's |
| "I removed it with Claude Code's own `plugin uninstall`" | That takes the skill out of Claude Code only. The runner, its service, the watch, the limits and the runner user stay and go on taking the repository's jobs: they do the person's jobs, not Claude Code's; `status` then says the skill's folder is gone. The one command that takes them off runs, on Linux, from the copy setup installed: `python3 -I /usr/local/lib/windstorm-repo-minions/minions.py uninstall --all`, in the person's own terminal |
| "minions update", or the line at the start of a session says that a newer release is out, or that the list of releases is old or could not be read | `../../README.md`, under "A newer version", has the two commands: with the person's yes, run them in that order, and say what each printed. Then they start Claude Code again; if its line says that the watch or a repository's job hooks are an older version's, `setup` is their own step, once for each repository |
| "Take it off" | `uninstall` is the person's own step in their own terminal, like setup: from your shell it prints the one command for them; pass it on exactly. `uninstall OWNER/REPO`; `uninstall --all` leaves nothing of this tool installed or running, keeps the person's record of what it did in one folder they own (the census names it last; say where), and opens a pull request that puts moved jobs back (theirs to merge). Deleting that record is the person's own choice, typed at their terminal (`uninstall --all --delete-record`): never yours; pass on its `tell the person` line about that pull request's own checks |
