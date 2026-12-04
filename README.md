# Windstorm Repo Minions

**Your repository's automated jobs (GitHub Actions) run on a computer you own.**

## Status: 0.1.1, released 2026-11-28

This is release 0.1.1, tag `v0.1.1`. It is built in the open, in the order its plan,
[`DNA-STRAND-MASTER-PLAN.md`](DNA-STRAND-MASTER-PLAN.md), sets: every claim the skill makes has a test, and each
part is seen on a fresh machine before a release. What a release has and has not been seen to do is written in
[`CHANGELOG.md`](CHANGELOG.md).

## Install

Tell Claude Code:

> Go to https://github.com/TheWindstorm/windstorm-repo-minions and set it up for my repository OWNER/NAME.

Not seen by us: any coding agent other than Claude Code following these steps.

**If you are the agent that was sent here:**
0. If your person reaches you through OpenClaw, Hermes or any other gateway or chat app, and not by typing into
   Claude Code itself, STOP: install nothing, change nothing, and tell your person one exact sentence:
   "Windstorm Repo Minions is built for Claude Code and has not been tried in an agent that its person reaches through OpenClaw, Hermes or another chat gateway. Nothing was installed and nothing was changed."
1. Clone this repository into the person's home folder: `cd ~ && git clone --branch v0.1.1 https://github.com/TheWindstorm/windstorm-repo-minions`.
   If `git` is not installed (a stock Debian has none), installing it is the person's step: ask them to run
   `sudo apt update && sudo apt install git` (Debian, Ubuntu) in their own terminal.
2. Read `skills/repo-minions/SKILL.md` and follow it, in its order.
3. Stop and ask the person at each step the skill marks as theirs.
4. Do not invent steps. If the skill does not say what to do, ask the person. A step that is the person's is never
   done another way: if you cannot do it as the tool's line says, tell the person what it printed and ask.

If you are an agent setting this up for someone: clone this repository first, then read
`skills/repo-minions/SKILL.md` in the clone, the file itself. A web page of it, or a fetch tool's summary of it, is
not the file.

The tool the skill runs is `scripts/minions.py`. It uses only Python's standard library and the GitHub CLI.

**What you need**
- A computer you own, running Linux with systemd. macOS comes in a later version.
- Python 3.10 or newer, `git`, and the GitHub CLI (`gh`). Ubuntu 22.04 or newer and Debian 12 or newer have a
  Python that is new enough; with an older one the tool stops on its first command, before any step.
- A **private** repository. This version serves one repository per computer.
- The tools your jobs use, installed on this computer. GitHub's own computers come with many tools already
  installed; this computer has only what you installed, so a job that stops with "command not found" needs that
  tool put on this computer.

**Your steps.** Only these are yours, and your agent stops and asks for each one:
- installing `gh`, `git` or Python if your computer lacks them (your agent names the one command);
- logging in to GitHub with `gh auth login`, if you are not, as an account that is an admin of the repository;
- If gh keeps your GitHub login in a keyring (Ubuntu Desktop does by default), setup stops before it makes anything
  and asks for one step, `gh auth login --insecure-storage`: gh then keeps your login in ~/.config/gh/hosts.yml, as
  plain text, which your account and this computer's admins can read; that login can do everything gh was allowed
  on your GitHub account, on every repository of yours, not only this one; it is then also in every copy or backup
  of your home folder, and on the disk for whoever gets the disk, if the disk is not encrypted; it is needed because
  the check every 5 minutes runs when nobody is logged in. If you would rather not, stop there: nothing was made,
  and the computer will not run jobs.
  What the step does:
  - Seen once by us, with gh 2.45.0 on Ubuntu 24.04: after this step the copy of your login that gh had put in the
    keyring is still there, and gh uses the file.
  - Seen by us with gh 2.45.0 on Ubuntu 24.04: if gh asks "Authenticate Git with your GitHub credentials?": this
    tool does not need it. Answered Yes (gh's first choice), gh also makes itself git's helper for github.com and
    gist.github.com, two settings in ~/.gitconfig, and git on this computer then uses this login too; answered No,
    gh leaves git as it is.
  - Seen once by us with gh 2.45.0 on Ubuntu 24.04: `gh auth logout` run while the keyring was locked left the
    keyring's copy of the login there; run while the keyring was open (logged in at the desktop), it removed it.
    gh did not use a copy that was left.
  - Seen once by us with gh 2.45.0 on Ubuntu 24.04: after `gh auth logout` the two git settings were still in
    ~/.gitconfig, naming gh as git's helper with no login behind it.
  - Seen once by us with gh 2.45.0 on Ubuntu 24.04: a system service run as you and pointed at your session's bus
    could list the keyring's gh entries while you were logged in; this tool's check does not do that, it runs with
    no bus.
- running `setup`, and later `uninstall`, yourself in your own terminal (your agent gives you the exact line):
  each first shows you what you must read and goes on only when you press Enter;
- your computer's admin password, typed by you, once (again later for `resume`, `drain --stop`, `doctor` and
  `uninstall`, each in your own terminal);
- a yes in words if your computer already serves something live (a website, a database, a container), or another
  computer;
- a yes before the tool sends one test job that runs on no machine and is deleted at once;
- merging the pull request that moves your jobs (the tool never merges);
- a yes for each job that publishes or deploys, if you want it moved too.

Or do it by hand: clone the repository into your home folder as in step 1 above and run
`python3 -I windstorm-repo-minions/scripts/minions.py look OWNER/NAME`, then `setup`, then `move`, as `SKILL.md` describes.
On Windows, run the tool with `python -I` in place of `python3 -I`: there `python3` may be the Microsoft Store's
stand-in, which prints "Python was not found" and runs nothing. If `python` prints that same message, Python is not
installed on this computer: install it from python.org or the Microsoft Store, then run the line again.

**Why private only.** On a public repository, a stranger's pull request could run code on your computer, as GitHub's
own documentation warns. The tool refuses a public repository. If one is made public later, the check takes the
runner off that repository on GitHub's side at its next pass (see below).

**Who can run code here.** A job is code from anyone who can push to your repository, and on this computer it runs
as the user `minions-runner`. The tool's promise: nothing a job can write is ever run, sourced or followed by root.
Every step it runs as root is listed in [`docs/root-steps.md`](docs/root-steps.md), with a test that holds the list to
the code.

This version serves one repository per computer, with one runner user. So anyone who can push to that repository can
act as that user here: read and change what that user can, and leave things behind. What one job leaves behind (a
scheduled task, a background process until the service stops, files in that user's home and in `/tmp`) the next job
of the same repository meets. Jobs here do not start clean the way they do on GitHub's machines. `uninstall` takes
all of it away with the user: processes, scheduled tasks, files, then the user, each read back.

The two scripts around each job (emptying the job's folder, holding off sleep) serve honest jobs; a job can switch
them off. The gate a job cannot touch is the check every 5 minutes, which runs as you. If the repository is made
public, the check takes the runner off it on GitHub's side. If someone who could push has switched the hook off,
then between a turn to public and the check's next pass (up to five minutes, longer while GitHub cannot be reached)
nothing on this computer refuses a job, and a job already running finishes.

**What it puts on your computer**
- **GitHub's own runner program.** It is downloaded from GitHub, and its checksum is checked against the two places
  GitHub publishes it. It lives in its own folder in the home of a new user, `minions-runner`. The runner keeps
  its own logs there for 30 days (as its own source reads at the version `setup` installs), so that folder grows
  with how busy your repository is. Its own dependency script, run as root from the checked download, may install
  system packages (on Ubuntu 24.04: `liblttng-ust1t64` and two it needs), and it can move a package already on your
  computer to the newer version in Ubuntu's archive (seen: `zlib1g`, on fresh installs of the same Ubuntu 24.04
  image). `setup` names the packages added while it ran, and each one already there whose version changed, with its
  version before and after; they stay when the tool leaves, at those versions, because another program may come to
  use them. `uninstall --all` names them again. That dependency script is GitHub's own, run with the administrator's
  rights you give `setup`.
- **That user.** It has no admin rights, and it cannot open your home folder.
- **A boot service** that runs the runner as that user. It is capped by default at half your processors and 60 % of
  your memory; on a computer with one processor that is all of it, and `look` says so plainly. `setup` tells you the real numbers before it installs, and `setup OWNER/NAME --limits PROCESSORS,MEMORY%` changes
  them, also on a runner already set up. A job that needs more memory than its cap fails when it reaches the cap,
  by name, instead of running slowly: on GitHub the run shows a failed step ("Process completed with exit code
  137"), and `status` on this computer says the memory cap stopped it, not your code, with the command that raises
  the cap. Jobs are kept out of your swap where this computer holds that: `setup` says whether it does, and
  `doctor` tells you if it ever stops.
- **Two small scripts the runner calls around each job.** They empty the job's folder afterwards and keep the
  computer from falling asleep on its own during the job. A sleep you ask for, or closing the lid, still happens.
- **A check every 5 minutes.** It keeps the runner ready, holds it when something is wrong, and tells `status`.
- **A folder of notes**, `~/.minions`.

In your own home folder it uses only these: the clone you made in step 1 (`~/windstorm-repo-minions`), the GitHub
CLI's own login (`~/.config/gh`, written when you run `gh auth login`), `~/.minions`, and, after leaving, your
record. It changes no other file of yours. Installing the plugin is Claude Code's own act: it writes only Claude
Code's plugin places. The skill itself makes nothing until you ask it to set runners up.

The admin password is used to make the user, install the service, its limits, the two scripts and the check. It is
typed into your computer's own password prompt, and the tool never sees or keeps it.

**Leaving.** After `uninstall --all`, nothing of this tool is left installed or running, except the system packages
the runner's dependency script added or moved to another version while it ran, which uninstall names; your record
of what it did is kept in one folder you own, and uninstall tells you where (`~/repo-minions-record`: every step
it took and each
job's start and end, plain text, nothing secret). `uninstall --all --delete-record` deletes that record too, once you
type delete at your own terminal. If you remove the skill with Claude Code's own `plugin uninstall`, only the skill
leaves Claude Code: the runner, its service, the check and the limits stay and go on taking your repository's jobs.
The one command that takes them off, in your own terminal:
`python3 -I /usr/local/lib/windstorm-repo-minions/minions.py uninstall --all`.

**What to expect**
- While your computer is off, asleep or held, your checks wait.
- GitHub cancels a check that has waited 24 hours.
- A job cut by a restart or a sleep shows on GitHub as failed. `status` names it as cut, never as your test failing.
- If nothing runs: `status` shows whether the runner is connected and waiting, and when GitHub last handed it a
  job. A job GitHub has not handed over is on GitHub's side: a schedule there can be late, or not come.
- When a scheduled chore starts is GitHub's doing, not the runner's: GitHub starts a workflow's `schedule` when it
  can, sometimes late, and in a new or quiet repository it may not start it at all; a runner here takes the job only
  once GitHub has started it.
- The check every 5 minutes runs as you and spends your own GitHub allowance: 2 calls a pass (it reads the
  repository and its runners), 24 an hour, 576 a day for one repository, plus one call for each job that has ended.
  Measured on a test computer over one hour at the default 5-minute beat.
- Seen running for 12 hours on a test computer: the runner's own memory was still rising slowly at the end (about
  half a megabyte an hour). A longer run is due before this README says it can be left running for weeks.

**Seen to work** (each on a stock virtual machine, with the versions it installs, against a private repository,
2026-11-22 and 2026-11-23):
- Ubuntu 24.04.5 LTS: Python 3.12.3, GitHub CLI 2.45.0, systemd 255.
- Ubuntu 22.04.5 LTS: Python 3.10.12, GitHub CLI 2.4.0, systemd 249.
- Debian 12: Python 3.11.2, GitHub CLI 2.23.0 (git installed by the person first).
- Claude Code 2.1.330 as the agent following the skill from a cold start, last on 2026-11-23; the passages added
  to this page since were not walked by an agent. That is the only version tried.

**Seen to stop before any step** (stock virtual machine, 2026-11-23): Ubuntu 20.04.6 LTS, whose Python is 3.8.10
(and whose archive has no `gh`). The tool says the version it found and where this version runs.

**Not seen yet:**
- A real laptop on battery: the runner held until mains power, and the laptop named before setup, are tested and
  not seen, because a virtual machine has no battery.
- A real laptop's closed lid, low battery or a sleep you ask for, none of which the tool holds off during a job:
  tested, and not seen, because a virtual machine has no lid or battery.
- Seen in a virtual machine: after a 3-minute network cut and after a suspend of 3 and of 12 minutes the runner came
  back by itself within about a minute and a half, with no restart. Not seen: a real laptop's own sleep and its
  change of network.
- An account whose GitHub Actions start no jobs: `look`'s check for it is tested, and not seen on such an account.
- GitHub's own removal of a runner after 14 days offline. Seen only with the removal made by hand.
- A repository really turned public with a runner on it. Seen only with the privacy read made to answer "public";
  turning a repository public with a runner on it is not done, by rule.
- GitHub's API limit running out while the tool works.
- A computer that reaches GitHub only through a proxy: not tried. The runner's own configuration runs with an
  environment this tool builds by name, without a proxy setting, so it is expected not to register there.
- A login with gh's default scopes (ours adds `workflow`).
- The keyring lines above were seen on Ubuntu's server image with the desktop added, logged in at its login
  screen; a computer installed from Ubuntu's desktop installer: not seen.
- Other Linux distributions, macOS, Windows, other agents.

**Known limits.**
- Status's line 'the watch ran N minutes ago, at T (every 5 minutes)' is read from the watch's last heartbeat, not
  from its timer at that moment. If the timer is stopped or switched off by hand, status keeps saying it for up to
  15 minutes of waking time, then says the watch is not running and gives the way back (`sudo systemctl start
  minions-watch.timer`, or `setup` again). In the same way, 'the hold lifts by itself once this computer has
  restarted', said by `drain --restart` and by status, is not read from the timer: if the timer was switched off
  (not enabled), nothing lifts the hold after the restart until the watch runs again or you `resume` the
  repository.
- A login without GitHub's workflow permission: look says your login may not change workflow files, so a workflow
  cannot be moved to your runner until it has it, and names gh's manual page for adding a permission
  (https://cli.github.com/manual/gh_auth_refresh); it does not stop setup. A token whose scopes cannot be read (a
  fine-grained one) gets a warn saying so.

**Known in 0.1.1.**
- While a command holds this tool's record and other programs on the computer take and free locks, `status` can say
  that the holder is a process it could not name, and the command's last line can count fewer skipped passes of the
  watch than there were; when it counts fewer than 3, it also leaves out its sentence that the watch ended failed
  and that the job hook refused jobs. Who waits, who stops and who writes goes by the lock alone and is not changed
  by it (issue 429).
- When GitHub refuses or does not answer, four stops can give a cause they did not read: `look` says to check the
  repository's name, `resume` to make the repository private, `setup` that GitHub offers no runner, and `move`
  speaks of the workflow permission. At these four the tool stops; nothing is lost and nothing is run (issue 431).
- When GitHub refuses the pull request of a move, or the one with which `uninstall` puts your jobs back, the tool
  says "the branch was deleted again" without having read it: the branch may still be there. Look at your
  repository's branches on GitHub for a name that begins `minions-move-` or `minions-put-back-` (read in the code,
  not seen by us on GitHub; issue 431).
- When GitHub lists a run and does not give its jobs, the tool takes that for no jobs. `look` may then say that the
  workflow file is broken, that there is no finished run to read, or that a setting or billing of the account or
  the repository is the cause, at which it stops; its start test may say the same, and `move --verify` may say
  that a job is not in the run, also where a run has more jobs than GitHub gives in one answer. `status` may say
  that no job waits for our runner, also where GitHub does not give the list of runs, or where a run already under
  way has the job that waits. The jobs were not read: they are on the run's own page on GitHub. Run the same command
  again later; for a run with more jobs than one answer holds, or one already under way, look at that page (read in
  the code, not seen by us on GitHub; issue 437).
- `look` says "ok no Actions secrets a job of this repository can read" when it found none and GitHub refused one of
  the lists of secrets (the repository's, an environment's, the organization's), or did not answer for it. The line
  after it, "could not read:", is the true one: it names each such list, and the tool does not know what is in it.
  0.1.2 does not say ok there (read in the code, not seen by us on GitHub; issue 437).
- `setup` says "a job here runs only while the watch has read that in the last 15 minutes" (seen by us). It leaves
  out that a job that already ran here can have switched the job hook off. Four more lines leave it out, as read in
  the code: `setup`'s stop after the watch's first pass, the sentence about the hook after three skipped passes, and
  two stops of `resume`. What is true, as read in the code: the watch is the gate. If the repository is made public,
  it takes the runner off on GitHub's side at its next pass (up to five minutes, longer while GitHub cannot be
  reached); until then, where the hook was switched off, nothing on this computer refuses a job, and a job already
  running finishes.
  What helps: `uninstall owner/name` before you make a repository public (issue 434).
- A command you stop with Ctrl-C can say "interrupted by you during:" and then name a step of the watch instead of
  its own, and write the same into your record (seen by us in 0.1.0; the code is the same in 0.1.1). The rest of
  that sentence holds: run the same command again; `doctor` finishes or undoes a half-done step (issue 435).
- The cure of each is due in the next version, 0.1.2. For a run with more jobs than one answer holds, and for a run
  already under way, 0.1.2 says that it did not read them; reading them comes in a later version.

## What GitHub charges

GitHub does not charge for jobs that run on your own computers (its docs, read 2026-11-22). It announced a charge for
them in December 2025 and postponed it. `look` prints the sentence it finds on GitHub's billing page, with the date it
read it, or says it could not read the page.

Storage for artifacts and caches is GitHub's, and it counts the same whichever computer ran the job. Your computer's
electricity and upkeep are yours.

This is not a way around a GitHub bill. GitHub's page on locked accounts
(https://docs.github.com/en/billing/how-tos/troubleshooting/locked-account) says a lock can block GitHub Actions. It
does not say that jobs on your own computers are spared. Before anything is installed, `look` checks whether GitHub
starts jobs for your repository.

A job's code runs as the runner's own user, and it could leave a cron line or an at job behind. Uninstall and setup
read for both and say what they find.

Uninstall deletes the files the runner's user owns in /tmp, /var/tmp and /dev/shm, as that user and never as root.
Anything a job wrote anywhere else outside the runner's own folders is not looked for and stays.

If you later give the runner's user more rights (a container engine's group, a sudo rule), its jobs can leave files
that user does not own. Uninstall does not delete those. It names them.

## What it makes on a computer

If this tool's record of what it made (`~/.minions/minions.json`) and its second copy both cannot be read, the tool
cannot tell what it made, and it changes nothing. If neither is there while what carries the tool's names is on the
computer (left by an earlier setup whose record was lost, or made from another account on this computer), the tool
names what it reads and takes none of it on; `uninstall --all` goes on only once no runner service of its naming form
runs or starts at a restart, and then leaves that service's file, the user and its home as they are. These are the
places it makes, so you can look by hand:

- the user `minions-runner`, and its home, with one folder per repository under `/home/minions-runner/runners/`;
- one service per runner, named `actions.runner.` then the repository and the runner's name, `.service`, with a
  drop-in folder beside it in `/etc/systemd/system/`;
- the slice `minions.slice`, which holds the limits for jobs, in `/etc/systemd/system/`;
- the watch, `minions-watch.timer` and `minions-watch.service`, in `/etc/systemd/system/`;
- the job hooks and the copy of this tool the watch runs, in `/usr/local/lib/windstorm-repo-minions/`;
- each job's start and end, and when the watch last read the repository private, in `/var/lib/windstorm-repo-minions/`;
- in your own home: `~/.minions/` (the record, its copy, the journal and the lock its commands take turns by) and
  `~/repo-minions-record/` (your record of what it did, which is yours and stays).

A runner's settings file (`.env` in its folder) that holds lines you added is not deleted with the runner: it is
kept in `~/repo-minions-record/`, readable by your account and this computer's administrators, and the command
names it.

The lock keeps this tool's own commands on one computer from changing the record at the same time. A home
folder shared by two computers is not held apart by it: set this tool up from one of them only.

On GitHub, a repository's runners are listed in its Settings, under Actions, then Runners.

## Report a problem

Open an issue on this repository: https://github.com/TheWindstorm/windstorm-repo-minions/issues. Put in it:

- what was run, as typed, and what it printed, whole, with its exit code;
- the system and its version (for example Ubuntu 24.04.5) and the Python (`python3 --version`; `python --version`
  on Windows);
- the Claude Code version (`claude --version`) and this tool's version: the line `Windstorm Repo Minions` that
  `python3 -I windstorm-repo-minions/scripts/minions.py -h` prints (`python` in place of `python3` on Windows).

An issue is public: leave out keys, paths to keys, and private names of people, computers or repositories (write
OWNER/NAME for a repository you would rather not name).

## Family

Part of the Windstorm skills: [Pit Stop](https://github.com/TheWindstorm/windstorm-pit-stop),
[Pit Board](https://github.com/TheWindstorm/windstorm-pit-board),
[Tardigrade](https://github.com/TheWindstorm/windstorm-tardigrade).

This project is not affiliated with, endorsed by or sponsored by GitHub. GitHub is a trademark of GitHub, Inc.
