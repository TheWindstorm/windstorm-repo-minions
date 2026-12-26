# Windstorm Repo Minions

**Your repository's automated jobs (GitHub Actions) run on a computer you own.**

This skill's page, beside the other Windstorm skills: https://thewindstorm.ai/plugins/

**Built for a person's own Claude Code.** It has not been tried inside a chat-gateway agent (OpenClaw, Hermes, or any
agent a person reaches through a chat app), and nothing of it should be installed into one, by that agent or by a
session installing it for someone else.

**On Windows:** this version runs on Windows 11 (x64). Setup makes the runner a Windows service under an account of its
own with no administrator rights; the check on it runs while you are signed in. It sets no processor or memory limit there
and does not hold off sleep. It needs Git for Windows and Python. Setup was not tried on Windows 10; on a Mac this
version stops and says so before it does anything.

## Status: 0.1.6

This is release 0.1.6, tag `v0.1.6`. It is built in the open, in the order its plan,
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
1. Clone this repository into the person's home folder, in the two lines below. On Windows, before the first of them,
   the person installs Git for Windows from https://git-scm.com, where it is not there yet, and opens a new terminal.
   The lines: `cd ~`, then
   `git clone --branch v0.1.6 https://github.com/TheWindstorm/windstorm-repo-minions`.
   If `git` is not installed (a stock Debian has none), installing it is the person's step: ask them to run
   `sudo apt update && sudo apt install git` (Debian, Ubuntu) in their own terminal. On Windows, Git is needed for
   this clone and for Claude Code's own catalog add (`claude plugin marketplace add`), which without it stops with
   "Failed to clone marketplace repository: Command 'git' not found or is in an unsafe location" (seen on Windows
   11): installing Git for Windows from git-scm.com is the person's own step, and then a new terminal. An
   install line typed after a catalog add that failed says "No marketplace by that name has been added" and nothing of
   Git (seen on Windows 10 and 11): the add had failed, so go back to it. Git can be
   installed and still not found by name: the same words came again in a new PowerShell (seen on Windows 11 over
   ssh, with Git in `C:\Program Files\Git` and its `cmd` folder not on the PATH). Then run, in PowerShell,
   `$env:Path += ';C:\Program Files\Git\cmd'`, and the line again in the same window (seen on Windows 11 over ssh:
   the catalog add and the plugin install then worked). It lasts only for that window: in a later PowerShell the
   catalog's update stopped on Git again. To keep it, the person adds that folder to Path under "Edit environment
   variables for your account", which the Start menu finds. For a line that starts with `git`, PowerShell's own words
   are "The term 'git' is not recognized as the name of a cmdlet, function, script file, or operable program"
   (PowerShell 7 says it in almost the same words): the steps are the same two, Git for Windows where it is not
   installed, and that `$env:Path` line where it is. On Windows, Claude Code's native installer can leave
   `claude` off the path: it says that its folder, `.local\bin` in the person's own folder, is not in the PATH and
   does not add it (seen on Windows 11 with Claude Code 2.1.346). Where a line that starts with `claude` is not
   found there, adding that folder to their PATH, by the steps the installer prints, and opening a new terminal is
   the person's own step.
2. Read `skills/repo-minions/SKILL.md` and follow it, in its order.
3. Stop and ask the person at each step the skill marks as theirs.
4. Do not invent steps. If the skill does not say what to do, ask the person. A step that is the person's is never
   done another way: if you cannot do it as the tool's line says, tell the person what it printed and ask.
5. Where this skill is installed as a plugin, tell the person: Claude Code does not update this plugin by itself until
   you switch that on. The step is theirs: type `/plugin`, open the Marketplaces tab, choose the catalog this plugin
   came from, and choose "Turn on auto-update". It counts for every plugin of that catalog. A clone is never updated
   by itself.

If you are an agent setting this up for someone: clone this repository first, then read
`skills/repo-minions/SKILL.md` in the clone, the file itself. A web page of it, or a fetch tool's summary of it, is
not the file.

The tool the skill runs is `scripts/minions.py`. It uses only Python's standard library and the GitHub CLI.

**What you need**
- A computer you own, running Linux with systemd, or Windows 11. macOS comes in a later version.
- Python 3.10 or newer, `git`, and the GitHub CLI (`gh`). Ubuntu 22.04 or newer and Debian 12 or newer have a
  Python that is new enough; with an older one the tool stops on its first command, before any step.
- A **private** repository. This version serves one repository per computer.
- The tools your jobs use, installed on this computer. GitHub's own computers come with many tools already
  installed; this computer has only what you installed, so a job that stops with "command not found" needs that
  tool put on this computer. On Windows, `look` says whether your jobs will find git and bash here.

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
- a yes before the tool sends one test job that runs on no machine: its branch is deleted when the test ends, and
  its run too once GitHub has made it (a run GitHub makes later can stay, waiting for a machine that never comes,
  until GitHub ends it on its own). Where a repository has never had a run, `setup` needs this one: until a first run,
  GitHub was seen to offer no runner to download there;
- a yes in words if Claude Code may update this skill by itself: `setup` says when that is off, and with `--updates-on`
  it switches it on, for every plugin of the same catalog; `uninstall --all` switches it off again,
  as before setup, unless another plugin from that catalog is installed then (it says which it did);
- merging the pull request that moves your jobs (the tool never merges);
- a yes for each job that publishes or deploys, if you want it moved too.

Or do it by hand, on Linux: clone the repository into your home folder as in step 1 above and run
`python3 -I windstorm-repo-minions/scripts/minions.py look OWNER/NAME`, then `setup`, then `move`, as `SKILL.md`
describes. On Windows every command of the tool runs too. Run it there in PowerShell, with the Python this computer has. It may
answer to `python` or to `py`, and where one of the two is missing the other can still work, so ask in this order:

1. Type `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; python -I -V`. If that prints Python 3.10 or newer, run
   `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; python -I windstorm-repo-minions\scripts\minions.py look OWNER/NAME`,
   then the others in the same form; `--version` in place of `look OWNER/NAME` prints the version.
2. If it prints anything else, type `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; py -3 -I -V`. If that prints
   Python 3.10 or newer, run
   `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; py -3 -I windstorm-repo-minions\scripts\minions.py look OWNER/NAME`,
   then the others in the same form.
3. Only if neither of the two gives you such a Python, there is none here that this tool can use: install the Python
   install manager from python.org, run `cd ~; py install default` in PowerShell, then start again at 1.

The `$env:` part keeps Python's install manager from
installing a Python just to run the line. Type these lines in PowerShell, as given: each starts with `cd ~`, because the Command Prompt looks for
`py` in the folder it is in before anywhere else, so in a folder somebody else wrote it could start their program in
place of Python. These lines are for PowerShell. In Command Prompt, open PowerShell first (type powershell and press
Enter). A `python3` line typed on Windows, with its file missing or with no file at all, can make Python's
install manager install a Python by itself (seen on Windows 11).

What you may see where a name has no Python behind it: `python` and `python3` either reach
the Microsoft Store's stand-in, which prints "Python was not found" and runs nothing (seen at a Windows 11 desktop), or
are not recognized at all (seen at another Windows 11 desktop). That is so after python.org's installer with its defaults
("Install Now") too: it puts `py` on the path and leaves `python` off it. With the Python install manager, python.org's
download for Windows today, and no Python installed through it, the `py` line stops with "No runtimes are installed. Try
running "py install default" first." (seen on Windows 11 over ssh). Where there is no `py` at all, PowerShell says "The
term 'py' is not recognized as the name of a cmdlet, function, script file, or operable program." and the Command Prompt
says "'py' is not recognized as an internal or external command, operable program or batch file." (seen on Windows 11
over ssh); a Python can still be there under the name `python` (seen on Windows 11).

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
  use them. `uninstall --all` names them again. Where a `setup` was cut while that script ran, what it added is not
  known, and both say so. That dependency script is GitHub's own, run with the administrator's
  rights you give `setup`; its package installer is told to ask nothing, so a package that would ask you something gets
  its own default answer.
- **That user.** It has no admin rights, and it cannot open your home folder. Its comment field says which `setup` made
  it, so a `setup` that was cut still knows it as its own.
- **A boot service** that runs the runner as that user. It is capped by default at half your processors and 60 % of
  your memory; on a computer with one processor that is all of it, and `look` says so plainly. `setup` tells you the real numbers before it installs, and `setup OWNER/NAME --limits PROCESSORS,MEMORY%` changes
  them, also on a runner already set up. A job that needs more memory than its cap fails when it reaches the cap,
  by name, instead of running slowly: on GitHub the run shows a failed step ("Process completed with exit code
  137"), and `status` on this computer says the memory cap stopped it, not your code, with the command that raises
  the cap. Jobs are kept out of your swap where this computer holds that: `setup` says whether it does, and
  `doctor` tells you if it ever stops.
- **Two small scripts the runner calls around each job.** They empty the job's folder afterwards and keep the
  computer from falling asleep on its own during the job. A sleep you ask for, or closing the lid, still happens.
- **A check every 5 minutes.** It reads that the repository is still private, holds the runner when the disk is low or
  a laptop runs on battery, takes it off a repository that was made public, and writes down what it read for `status`.
  It has no admin rights, so it cannot start a runner that stopped.
- **A folder of notes**, `~/.minions`, and small files that say what waits for you, in `~/.windstorm/holds`.

In your own home folder it uses only these: the clone you made in step 1 (`~/windstorm-repo-minions`), the GitHub
CLI's own login (`~/.config/gh`, written when you run `gh auth login`), `~/.minions`, `~/.windstorm/holds`, your record
(`~/repo-minions-record`, after leaving, or when `setup` kept a runner's settings file for you), and, where the skill
is a plugin, a note of which line each session has had, in the folder Claude Code gives the plugin for its data. Only
on your yes (`setup` with `--updates-on`) it writes one word in your Claude Code settings. It changes no other file of
yours. It reads Claude Code's own settings and its lists of plugins and catalogs, to say whether this skill is still
installed there and whether its updates are on. Installing the plugin is Claude Code's own act: it writes only Claude
Code's plugin places. The skill itself makes nothing until you ask it to set runners up.

The admin password is used to make the user, to run the runner's own dependency script, to install the service, its
limits, the two scripts and the check, and later for the commands that change or remove them. It is typed
into your computer's own password prompt, and the tool never sees or keeps it.

**A newer version.** Say "minions update" to Claude Code. Where this skill is a plugin there, it is two commands, with
the name of the catalog your plugin came from (`claude plugin list` shows it after the `@`): first
`claude plugin marketplace update CATALOG`, then `claude plugin update windstorm-repo-minions@CATALOG`; on Windows,
where `claude` is not found, step 1 above says what to do, and what to do where the first one stops on Git. The newer
version is used from the next start of Claude Code. The watch on your computer goes on with the copy that `setup` put
there, until you run `setup` again, and so does each runner with its two job hooks: run it once for each repository (a
job may be running meanwhile); on Windows, in a terminal with administrator rights, as the first time. On Linux it also
puts this version's settings file of the runner's service in place and has the system read it again; nothing is stopped.
The line at the start of a session says so. `status` says whether Claude Code updates this
skill by itself: on, off, or could not be read, and what switched it off. A clone has no such commands: clone the newer
release into a folder of its own.

**Leaving.** After `uninstall --all`, nothing of this tool is left installed or running, except the system packages
the runner's dependency script added or moved to another version while it ran, which uninstall names; your record
of what it did is kept in one folder you own, and uninstall tells you where (`~/repo-minions-record`: every step
it took and each job's start and end, in plain text, with no login or key of this tool's own; a runner's settings file
(`.env`) that was kept for you there holds your own lines, and such a line can be a key or a password: read it before
you share or back up that folder). `uninstall --all --delete-record` deletes that record too, once you
type delete at your own terminal. Where something stayed on this computer, the list of it, `left-behind.txt`, is left
there for you to delete. What belongs to the runner's user goes, also a file you gave to it. Your own files stay, and uninstall
names them. If you remove the skill with Claude Code's own `plugin uninstall`, only the skill
leaves Claude Code: the runner, its service, the check and the limits stay and go on taking your repository's jobs.
The one command that takes them off, on Linux, in your own terminal:
`python3 -I /usr/local/lib/windstorm-repo-minions/minions.py uninstall --all`.

**What to expect**
- While your computer is off, asleep or held, your checks wait.
- GitHub cancels a check that has waited 24 hours.
- A job cut by a restart or a sleep shows on GitHub as failed. `status` names it as cut, never as your test failing.
- The last line of `status` is the outcome: GREEN, each job that asks for this computer is taken within 30 minutes; HELD,
  with why jobs wait, since when, how many and for how long, and what ends the hold; RED, with each job that is not taken
  and why, or what would keep the next one from landing here; or "could not be read", with what was not read. A job
  that has waited past the 30 minutes behind a hold is RED. A script reads it from the exit code: 5 for RED and 6 for
  not read, where no other line of `status` sets one; HELD is 0, as GREEN is, since a hold is asked for. A job that GitHub cancelled after it waited 24 hours is RED for a day, except one of a run made
  more than three days ago and run again.
- If nothing runs: `status` shows whether the runner is connected and waiting, and when GitHub last handed it a
  job. A job GitHub has not handed over is on GitHub's side: a schedule there can be late, or not come.
- When a scheduled chore starts is GitHub's doing, not the runner's: GitHub starts a workflow's `schedule` when it
  can, sometimes late, and in a new or quiet repository it may not start it at all; a runner here takes the job only
  once GitHub has started it.
- The check every 5 minutes runs as you and spends your own GitHub allowance: 2 calls a pass (it reads the
  repository and its runners), and 2 more every half hour (whether GitHub starts its jobs): 28 an hour, 672 a day for
  one repository. Each job that has ended adds one call, once; one
  that failed adds two, or three when `status` can say why it was stopped. Where this computer stopped while a job ran
  and GitHub refuses its notes on that job, those three are spent again at each check, for 12 checks at most. A run that
  GitHub did not start adds one or two each half hour, for as long as it is the last. The 2 calls a pass were measured
  on a test computer over one hour at the default 5-minute beat, with jobs that went well; the others are counted in a
  test.
- Seen running for 12 hours on a test computer: the runner's own memory was still rising slowly at the end (about
  half a megabyte an hour). A longer run is due before this README says it can be left running for weeks.

**Seen to work** (each on a stock virtual machine, with the versions it installs, against a private repository,
2026-11-22 and 2026-11-23):
- Ubuntu 24.04.5 LTS: Python 3.12.3, GitHub CLI 2.45.0, systemd 255.
- Ubuntu 22.04.5 LTS: Python 3.10.12, GitHub CLI 2.4.0, systemd 249.
- Debian 12: Python 3.11.2, GitHub CLI 2.23.0 (git installed by the person first).
- Claude Code 2.1.330 and 2.1.331 as the agent following the skill from a cold start (each read from the session's
  own record), last on 2026-11-23 with 2.1.331; the passages added to this page since were not walked by an agent.
  Those are the only versions tried.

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
- Other Linux distributions, macOS, other agents.
- `move`, a job from GitHub, the watch by itself while you are signed in, and a restart of the computer, on a real
  Windows. `look`, `setup`, `status`, `doctor`, `watch`, `drain`, `resume` and `uninstall` ran on one Windows 11 laptop on
  2026-12-23, typed over ssh in an account with administrator rights, with stand-ins of ours for GitHub and for its
  runner program; the Windows service, its account and the scheduled task were real there. What `look` reads was read on
  Windows 10 laptops too. This project's own tests run on GitHub's `windows-2025` image too. A test of something Windows does not have (`sudo`, `systemd`, a hook written for a shell) is
  skipped there by its name, with its reason, and counts as not run, never as passed. The check that each promise in
  [`PROMISES.json`](PROMISES.json) is kept by a test that passed runs there as well, and it names each promise whose
  test does not run there.

**Known limits.**
- A new Windows may not have the certificate behind a site this tool reads yet. Then Windows' own `curl.exe` asks that
  same address once, with no login; Windows itself may then fetch the certificate from Microsoft, as it does for its
  own programs. The certificate is always checked.
- On Windows without git, GitHub's `actions/checkout` cannot unpack a repository whose folder and file names, one inside
  the other, are very long. `look` measures them and names the longest that does not fit (row R412); installing Git for
  Windows for every account of the computer is what helps.
- On Windows this version sets no processor or memory limit and does not hold off sleep while a job runs; `setup` says
  both before you agree. It serves one repository per computer there too, and setup was tried on Windows 11 alone:
  Windows 10 was not tried yet. Jobs run in an account of the runner's own, not an administrator's, and Windows closes your
  profile folder to it (`setup` does not check that). A folder made straight under `C:\` or on another drive, a USB
  stick too, is usually open to every account of the computer, and so are the Public folders: a job can change and delete what
  is in them. `setup` names the ones it finds open before you agree, and changes no rights on them. Keep such work in your
  profile folder, or run only repositories whose code you trust. Its watch runs while you are signed in. A
  job that comes while you are not, after a restart say, still runs: once the watch's last read is 15 minutes old, the job
  hook asks GitHub itself, without a login, whether a stranger can see the repository, and lets the job run only when
  GitHub shows a stranger no such repository. When GitHub gives no clear answer, or that computer cannot reach
  GitHub without a login (behind a company's proxy, say), the job waits about 6 minutes and then fails on GitHub: with no
  clear answer no job runs. This tool never asks for your Windows
  password and keeps none: the service's account has no password, and the watch's task runs with your own sign-in. A Windows runner carries the label `minions-windows` where a Linux one
  carries `minions`, so neither takes a job meant for the other.
  `drain` and `resume` need no administrator rights there; stopping and starting the runner's service does, and they print
  that line for you to type. Windows may not count a start after Shut down as a restart (by Microsoft's documentation, not
  tried by us), so a hold made by `drain --restart` lifts by itself after Restart only.
- Status reads the watch's timer at the moment you run it, and gives the time of the watch's last heartbeat beside it.
  A timer that is stopped or switched off is said then, with the way back (`sudo systemctl start minions-watch.timer`,
  or `setup` again). Before you run `status`, the line at the start of a Claude Code session tells you of it (the next
  point), and so does a job refused on GitHub. 'The hold lifts by itself once this computer has restarted', said by
  `drain --restart` and by status, is said only where that timer is read as starting with the computer; where it is not,
  the line says what lifts the hold instead.
- After this computer's clock is changed (a day forward or back), status can say the watch ran "-N min ago" or that
  it is not running, for up to 5 minutes, until its next pass. Run status again after 5 minutes. Due 0.1.7
  (row R334, issue #582).
- `status` does not yet see it when GitHub stops starting your jobs after setup, by a billing lock on the account or
  GitHub Actions turned off for the repository: it can say all is well while no job of yours runs. Until 0.1.7 (row
  R333): if your jobs stop running, run `look OWNER/REPO`; when GitHub did not start the last finished run, it says
  so. With Actions turned off no workflow runs at all, and `look` does not see that either: the repository's Settings,
  under Actions, on GitHub, shows it.
- If GitHub refuses to start one workflow file of yours (seen with a file that calls another workflow which asks for
  more than the file allows it) and that was the last run to finish, `look` says that this is the account's or
  repository's setting or billing, and `setup` then stops. That can be false: your other workflows may run. Run
  `look OWNER/REPO --start-test`: it pushes a temporary branch with one small workflow file, sees whether GitHub starts
  it, and deletes the branch again. Due 0.1.7 (row R346, issue #594).
- `look` says "no Actions secrets a job of this repository can read" also where GitHub answered 404 for the list of
  environments, so an environment's secrets can be there unread. Look at the repository's Settings, Environments page
  on GitHub. Cured in 0.1.7, planned for 2026-12-26 (row R350, issue #598).
- After a start test, and after `look OWNER/REPO --delete-start-test-runs`, the line "deleted ..., but GitHub gave no
  clear answer when asked whether it is gone" can stand where GitHub refused the delete. Look at the repository's
  Actions and branches pages on GitHub. Cured in 0.1.7, planned for 2026-12-26 (row R351, issue #599).
- On a Linux computer whose system-wide setting for characters (`LC_CTYPE`, or `LC_ALL`) is not a UTF-8 one, the check
  that refuses jobs from a public repository can miss that it is public, until the watch next reads the repository.
  `LANG` alone does not cause it: setup gives the runner a UTF-8 one. Until 0.1.7, planned for 2026-12-26, set that one
  (both, where both are set) to a UTF-8 value on the computer that runs your jobs, and restart it (row R352, issue
  #601).
- When `uninstall`, or a `setup` run again after one that was cut, keeps a runner's settings file (`.env`) for you, it
  names the file, its number of lines and what it takes for the names of its variables, on the screen and in its
  journal. It takes for a name whatever stands before a "=". The last line of a key of several lines can be letters that
  end in "=", so that piece of your key can stand there. This is so in every version since 0.1.0. Until 0.1.7, planned
  for 2026-12-26: keep no key of several lines in that file. If one was there, look for the line with `kept-env-` in
  `~/.minions/journal.log`, and after `uninstall --all` in `~/repo-minions-record/journal.log`, and take that line out;
  leave it out of any output you share, too (row R369, issue #617).
- If `look` or `setup` says that GitHub could not be asked, with "API rate limit exceeded" or "HTTP 429" in the line,
  wait up to an hour and run it again; nothing on your computer needs a change (row R374, issue #623). This is so in
  every version since 0.1.0; due 0.1.8.
- Where a line of this tool says "HTTP 0", it read no answer from GitHub, which never gives that number. The cause can
  be GitHub's side, or your own network or proxy: check those and https://www.githubstatus.com, then run the same
  command again. The words around it, such as that GitHub refused a change or did not remove the runner, were not read
  from GitHub then (row R377, issue #626). This is so in every version since 0.1.0; due 0.1.8.
- "Held" can be false, and jobs of yours then go on landing here. When this tool holds the runner (for `drain`, for
  low disk or on battery) and GitHub refuses that or does not answer, our record still says held. The watch then does
  not ask again, though its line says that it will, and `doctor` and the line at the start of a Claude Code session
  can say that jobs are held. After a `drain` that failed this way, the watch takes no hold for low disk or battery
  either. `status` says "held for" only when GitHub lists the runner as held. Until 0.1.7, planned for 2026-12-26:
  when `drain` failed, or the disk is low or the computer is on battery and `status` does not say "held for", run
  `drain OWNER/REPO`, which asks GitHub again; when it is over, run `resume OWNER/REPO`, for such a hold does not lift
  by itself. The same the other way: when GitHub answers an error to `resume`, its line says that the runner is still
  held, which can be false; `status` says how it is. On battery, `resume` says that the hold lifts by itself once the
  computer is plugged in; that is so only for the hold the battery itself caused. After a `drain`, plug it in and run
  `resume` again (rows R379 and R381, issues #628 and #630). This is so in every version since 0.1.0.
- A runner can stay held after a restart that you prepared with `drain --restart`, and its jobs then wait. It happens
  when that command stopped at a refusal of GitHub's, or ended while a job still ran, and the computer was restarted
  without it being run again. Until 0.1.7, planned for 2026-12-26: run `drain --restart` again until it says "safe to
  restart now"; those holds are then lifted after the restart as its line says. If you have restarted already, or do not
  restart after all, `status` names each runner that is held: run `resume OWNER/REPO` for each one that should take jobs
  (row R380, issue #629). This is so in every version since 0.1.0.
- If GitHub gives no answer at the one moment `setup` asks it for a registration token, `setup` stops half-way and says
  what it left on your computer. Run the same `setup` command again: it goes on from there (row R378, issue #627). This
  is so in every version since 0.1.0; due 0.1.8.
- What reaches you by itself: when you start Claude Code on the computer that runs your jobs, one line says what is
  stopped, held, not read or behind there, since when, and what to say next. It comes once in a session, and again only
  when it says something else (a newer release of this skill: once in a session on each day). No line means that every part was read and is well, or that nothing is set up there. It
  reads that computer only: it asks GitHub nothing and uses no login. The one thing it keeps is which line each session
  has had (the newest 500 sessions), in the folder Claude Code gives this plugin for its data. It needs the plugin: the skill taken from a clone
  has no such line. It says nothing in a session with no
  person in it (Claude Code's print mode, its SDK): it tells by two facts that Claude Code's documentation does not name,
  seen reaching both of this plugin's hooks in Claude Code 2.1.348's print mode. Where Claude Code does not give them, it takes a person to be there:
  it may then say its one line where nobody is, and no more than that line.
  That GitHub does not start your jobs is read every half hour, so the line can come up to half an hour late.
- What `status` says on updates of this skill is read from Claude Code's own files and, on Windows, a company's value in
  the registry. Setup switches updates on for you on Linux only (`--updates-on`). Not read: a
  single project's settings and, where a company manages Claude Code, what it sends over the network or, on WSL, sets in
  Windows. Where Claude Code's copy of what a company sends can bear on updates, `status` says "could not be read" and
  names the place in Claude Code that shows it.
- Where nobody opens Claude Code: a refused job is red on GitHub, and that is the one thing that reaches you from this
  tool alone. Beside it, the check leaves one small file for each thing that waits for you, in `~/.windstorm/holds`, and
  takes it away once it is over. The files are for a program that tells you; this tool sends no notice of its own. Their
  form, and how to read them in one command, is in [docs/HOLD-FILE.md](docs/HOLD-FILE.md).
- A login without GitHub's workflow permission: look says your login may not change workflow files, so a workflow
  cannot be moved to your runner until it has it, and names gh's manual page for adding a permission
  (https://cli.github.com/manual/gh_auth_refresh); it does not stop setup. A token whose scopes cannot be read (a
  fine-grained one) gets a warn saying so.
- A step that needs admin rights and takes longer than the tool's time limit (10 minutes for nearly all of them, 15 for
  the runner's dependency script) is never ended by the tool. The command stops, names the step and how to see when it
  is through, and a later command starts nothing beside it. The same if you press Ctrl-C or close the terminal while the
  tool waits for such a step: the tool stops, and the step goes on to its own end. A step that is asking you something
  at that terminal, as sudo does for your password, ends when the terminal closes; what to do next is the same. Should a
  step never end, a restart of the computer ends it, and the same command then goes on.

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
  drop-in folder beside it in `/etc/systemd/system/` that holds its settings file, `50-minions.conf`. `setup`, run
  again, brings that file to its own version; one you changed yourself stays as it is, and `setup` names it;
- the slice `minions.slice`, which holds the limits for jobs, in `/etc/systemd/system/`;
- the watch, `minions-watch.timer` and `minions-watch.service`, in `/etc/systemd/system/`;
- the job hooks and the copy of this tool the watch runs, in `/usr/local/lib/windstorm-repo-minions/`;
- each job's start and end, and when the watch last read the repository private, in `/var/lib/windstorm-repo-minions/`;
- in your own home: `~/.minions/` (the record, its copy, the journal and the lock its commands take turns by),
  `~/repo-minions-record/` (your record of what it did, which is yours and stays), and the files
  `repo-minions.*.json` in `~/.windstorm/holds/` (what waits for you; other Windstorm skills keep theirs in the same
  folder, and `uninstall --all` takes only this tool's, then the folder where nothing is left in it).

A runner's settings file (`.env` in its folder) that holds lines you added is not deleted with the runner: it is
kept in `~/repo-minions-record/`, readable by your account and this computer's administrators, and the command
names it by its path and its number of lines, with no word of them. A version before 0.1.7 also wrote what it took for
the names of its variables, on the screen and in the journal, and a piece of a key of several lines could be among
them: `uninstall` names each such line of the journal, and leaves it to you to take out.

The lock keeps this tool's own commands on one computer from changing the record at the same time. A home
folder shared by two computers is not held apart by it: set this tool up from one of them only.

On GitHub, a repository's runners are listed in its Settings, under Actions, then Runners.

## Report a problem

Open an issue on this repository: https://github.com/TheWindstorm/windstorm-repo-minions/issues. Put in it:

- what was run, as typed, and what it printed, whole, with its exit code;
- the system and its version (for example Ubuntu 24.04.5) and the Python (on Linux, `python3 --version`; on
  Windows, in PowerShell, `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; python -I -V`, or `py -3 -I` for
  the last words where that is your line, so that Python's install manager installs nothing just to
  answer);
- the Claude Code version (`claude --version`; on Windows, where `claude` is not found, step 1 above says what to
  do) and this tool's version: the line `Windstorm Repo Minions` that,
  on Linux, `python3 -I windstorm-repo-minions/scripts/minions.py -h` prints (on Windows, in PowerShell,
  `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; python -I windstorm-repo-minions\scripts\minions.py -h`, or the
  same with `py -3 -I`).

An issue is public: leave out keys, paths to keys, and private names of people, computers or repositories (write
OWNER/NAME for a repository you would rather not name).

## Family

Part of the Windstorm skills: [Pit Stop](https://github.com/TheWindstorm/windstorm-pit-stop),
[Pit Board](https://github.com/TheWindstorm/windstorm-pit-board),
[Tardigrade](https://github.com/TheWindstorm/windstorm-tardigrade).

This project is not made or endorsed by Anthropic. It is not affiliated with, endorsed by or sponsored by GitHub. GitHub
is a trademark of GitHub, Inc.
