# Changelog

## 0.2.0 (2027-01-05)

This version runs on Windows 11 too: a computer of yours with Windows 11 can now run your repository's jobs. It was
set up, looked at and uninstalled on one Windows 11 laptop, with stand-ins for GitHub and for its runner program. In a
fresh Windows 11 virtual machine, with GitHub itself, it was set up, a real job ran and ended with success, and uninstall
took it away again. After a restart of that Windows, with nobody signed in, a second real job ran and ended with success.
It has not been watched on a Windows computer for several days yet.

If a runner is set up on your computer already, say `minions setup OWNER/REPO` to your agent once for each repository
after this update (in a terminal of your own: `python3 -I`, on Windows `python -I`, the path of `minions.py`, then
`setup OWNER/REPO`): the watch runs a copy of this tool that setup writes. It stops neither the runner, its service nor
a job that runs.

On Windows
- `look`, `setup`, `move`, `status`, `doctor`, `watch`, `drain`, `resume` and `uninstall` are there for Windows 11.
  All but `move` ran on that laptop, typed over ssh in an account with administrator rights. GitHub's runner
  runs as a Windows service under an account of its own with no administrator rights. `setup` and `uninstall` need a
  terminal with administrator rights, and stop at once in one that only looks like it. `doctor` runs without them too,
  and then names what it did not read (rows R327, R329, R331).
- What this version leaves out there, said by setup before you press Enter: no processor or memory limit and no hold on
  sleep. Setup was tried on Windows 11 alone: on Windows 10 it says that it was not tried there, and leaves the choice
  to you. As on Linux, it serves one repository per computer. The watch runs while you are signed in. A job that
  comes while you are not, after a restart say, still runs: the job hook asks GitHub itself, without a login, whether a
  stranger can see the repository, and lets the job run only when GitHub shows a stranger no such repository. With no
  clear answer the job waits about 6 minutes and then fails on GitHub. This tool never asks for your Windows password
  (rows R316, R407; seen with a real job in that virtual machine).
- Before you agree, `look` and `setup` say what a job can change on this computer: your profile folder is closed to it, as
  Windows makes it, but a folder straight under C:\ or on another drive, and the Public folders, are usually open to every
  account. `setup` names the open ones it finds and changes no rights on them (row R401).
- The check before a job lets it run only after it read that the watch found the repository private in the last 15
  minutes, or, where that read is older or not there, after GitHub itself showed a stranger no such repository. A check
  that fails, is cut short or cannot be read refuses the job (rows R305, R321, R407).
- The step after a job says that the job's folder was emptied only after it read it empty twice. A folder that is a
  link, or lies outside this runner's own work folder, is not touched; whatever stays is named in the job's log (row
  R308). Where a disk is mounted inside that folder, no file in it is touched, and the log says how to take the mount
  away; `uninstall` names each disk it took off its place in the runner's folder, and the disk's files stay (row R392).
- `setup`, run again, puts this version's hooks and the watch's copy in place in one step each, so a job that runs
  meanwhile meets the old one whole or the new one whole (row R319).
- What could not be read is said as that, with Windows' own words, never as "not there", "none" or "gone": the tool's
  folder, its scheduled task, the runner's service, the access of its files (rows R324, R325, R331, R335, R344).
- A file or folder that a cloud service such as OneDrive keeps online is not taken for a link any more. Real links are
  still refused and never followed (row R336).
- The tool's folders on Windows can be read by you from an ordinary window too, also where a window with administrator
  rights made them (row R343).
- A file that Windows refuses to replace, rename or delete for a moment, as when a virus scan has it open, is tried again
  for up to 5 seconds, and for no more than 10 in one command (row R403). A save of the tool's record that is still
  refused then stops the command, which says what it had done and the next step (row R303). A file that `uninstall` could
  not delete is named. A command that waits for another one names it (row R304).
- The job's log says that this version does not hold off sleep, and that a job is lost when the computer goes to sleep
  (row R394). In the first minutes after setup, `status` says that the watch's first pass is still to come, and by when,
  while you are signed in (row R395).
- No line you are asked to type on Windows joins two commands with `&&` or `||`, which Windows PowerShell 5.1 refuses.
  Where Python gives no path for itself, the line takes the README's own form and says "(in PowerShell)" (rows R320,
  R326).
- `status` says whether Claude Code updates this skill there, a company's settings in the registry included, and setup
  names the step in Claude Code that switches updates on; it does not switch them there itself (row R375).
- "Held" is said on Windows only where GitHub's list shows it (row R382). The journal goes into your record once, also
  after a cut (row R328).
- `look` says whether your jobs will find git and bash on this computer, and what a job meets where they are not found:
  a job runs in an account of the runner's own, which has none of what you added for yourself alone. Where Git is
  installed and only its folder is off the PATH, it names the folder to add. A runner that is here already keeps the PATH of the
  moment it started, and `look` says that too (row R388; a real job ran without git, none yet with a
  git installed later).
- The README and the skill ask for `python` first and for `py` second, and name the install only where neither gives a
  Python 3.10 or newer. Before this version they led with `py`, which was missing on Windows computers that had a Python (row
  R391).
- Where git is not found, the README and the skill show Windows' own words for it beside the step that mends it (row
  R323). A link planted where the tool keeps its files is refused there too, never opened (row R284).
- The one line that said, at the start of a session, that this version does not run on Windows is gone (row R342), and a
  command typed wrong gets the same usage text there as on Linux (row R358).

On Linux
- After a power cut in the middle of a job, the next job, or the stop of the runner's service, could end one other program
  of the runner's own account, never one of yours. Now only the hold against sleep that this tool took is ended there
  (row R405). `setup`, run once more, brings that to a computer that is set up: it also puts this version's settings file of
  the runner's service in place, `50-minions.conf`, and has systemd read it again. Nothing is stopped. A file you changed
  yourself stays, and `setup` names it.

On every system
- A call that GitHub never answered is said as that. Every version before wrote "HTTP 0", a number GitHub never gives,
  blamed GitHub's side alone, and sometimes said that GitHub had refused. Now the line says "GitHub did not answer (no
  HTTP reply)", then the GitHub CLI's own words with tokens and a proxy's password hidden, and both causes: GitHub's
  side, or your road to it. Right after the update `status` can still show the older words ("HTTP 0") until the watch's
  next pass (row R377).
- One silent moment of GitHub's no longer stops `setup` half-way. When nothing answers the call for the registration
  token, setup asks twice more, after 5 and after 15 seconds, and only then stops and says that it asked three times
  (row R378).
- Setup knows what to do where a repository has never had a run. GitHub was seen to give its list of runners to download
  only after a repository's first run, so setup stopped there with an empty list and no step that helped. Now it names
  the step: `look OWNER/NAME --start-test`, which makes one small run that runs on no machine; then setup again (row
  R386).
- When GitHub's limit for your login is spent, `look` and `setup` say so, until when, and to run the same command again
  then. Before, they named a proxy and no time (row R374).
- The watch asks every half hour whether GitHub starts the jobs of each moved repository. When it does not, the line at
  the start of a Claude Code session says it, since when, and the one next step (row R361).
- While a repository is on hold, after `drain` say, the last line of `status` begins with HELD: why, since when, how many
  jobs wait and for how long, and what ends the hold. Before, it said GREEN there for as long as no job had waited 30
  minutes. A job that has waited longer behind a hold is RED, as before (row R409).
- What waits for you can reach you where nobody opens Claude Code. For each thing that is held, stopped, gone or not
  read for long, the watch keeps one small file in `~/.windstorm/holds/`, for a program that tells you
  (docs/HOLD-FILE.md). This tool sends no notice itself. The lines that can show on a locked screen name no repository,
  person or computer (row R295). `uninstall --all` takes this tool's files there, and each of the two folders where
  nothing else is in it; it names what it took, and why a folder stays (row R383).
- Setup names `--updates-on` only where it can work. Where an environment variable or a company's settings switch
  Claude Code's updates off, it says which one, and that the word does not change it. Where it finds `false` written for
  this catalog, it says that this can be your own choice or left so by an earlier uninstall: the two look the same.
- `status` no longer says on or off about this skill's updates where a company's settings can decide it. It says that
  this could not be read, with the file and the place in Claude Code that shows it (row R373).
- The line at the start of a session comes once for each session, also where hundreds of sessions run on one computer
  or many start at the same moment (row R372).
- The process behind that line ends by itself: it gives up after 6 seconds. Before, where a read of a file hung and the
  session that had started it was gone by then, it stayed on your computer instead, one for each such session, until it
  was stopped by hand or the computer restarted. Every version before can leave one behind (row R387; not looked at on Windows).
- Where a read hangs, that line now also comes on a slow or busy computer: the tool gives up after 6 seconds and not after
  8, because Claude Code throws the line away 10 seconds after the start. A start that takes more than 4 seconds by
  itself still ends without a line (row R389).
- This project's checks now stop a next version in which a row, a test or a proof of the newest release has gone missing
  (row R385).
- The changelog of 0.1.7 said that this project's checks on GitHub are red for a fault only. That was too wide: one job,
  release-place, is red from the commit that names a new version until that version's tag is made and the main branch holds it,
  and row R341 now names it as the one exception. Where a green job's log holds the gate's line FAILED, on Windows and on a
  Mac, the job now says that the tests behind it are the known ones.
- Every command of its own that the tool prints for you now begins with the program that runs it, so you can paste it into
  a terminal as it stands. Before, most were a word alone, such as `uninstall OWNER/REPO`: a terminal does not know that
  word, and in PowerShell on Windows `move` is another command, which moves a folder of that name. On the pull request
  pages the steps name `minions.py`, and the page says what to put in front (row R396).
- The login step names the folder this tool reads gh's login from, where GH_CONFIG_DIR or XDG_CONFIG_HOME moved it in
  the shell your agent runs in. Before, the line stood alone: typed in your own terminal it logged in to your everyday
  gh, where another account then becomes the active one; `gh auth switch` puts that back (row R397).
- Where the shell your agent runs in sets `HOME` (on Windows `USERPROFILE`) to another folder than your account's own
  home folder, setup and move stop before any change and name both. Before, setup read the other folder, called that one
  closed to other users, and the watch did not find what setup had written down. A runner that was set up in such a run
  can be reached: status, resume, drain, doctor, restore and uninstall take `--home FOLDER`, and where they find no record
  they print that line. On Windows a record made with administrator rights is taken only where the folder's own list gives
  your account rights and no other person's account any. Where your account's home folder is not there, setup says to make
  it (row R398).
- `--version` prints this tool's name and version. Before, the pages spoke of the version and named no command for it, and
  that word ended as "typed wrong" (row R404).
- On Linux and Mac setup stops where it cannot read who may enter your home folder. Before, that was one warning and
  setup went on (row R399).
- Where a file stands at the place of this tool's own folder, the step says so and prints the line that sets the file
  aside. Before, it told you to make your home folder one you can write to, which did not help.
- `uninstall --all` names a file of its own that this computer refused to delete as its own. Before, it stood under "not
  written by this tool" (row R403).
- Times are shown as your computer's own clock shows them, with the zone: "12:30 PM EST". Before, every time was in
  UTC, as "17:30Z". Commands, file names, the record and the journal keep UTC (row R376).
- Setup hands over to the watch's first pass by two lock files in the tool's own folder. No other command of this
  version runs in between, and a command that was killed lets the next one in with no step of yours (row R297).
- Where the tool's record, or its second copy, cannot be read, the tool says so with the system's words. It never
  calls it gone, and it changes nothing then (row R338).
- Where the plugin is installed, nothing is set up and no Python 3 is found that it can run, the start of a Claude
  Code session says in one line what is missing and what to say next. Before, it said nothing (rows R311, R337).
- Where Windstorm Pit Board is installed for you, a repository whose jobs this computer does not take becomes one ask
  there, with the reasons and the next step, once the watch has read it so twice, at least 30 minutes apart. The ask is
  withdrawn by itself once the watch reads that the jobs are taken again. A watch that does not run cannot ask (row
  R348).
- A new Windows can now download the runner. Windows fetches some certificates only when a program of its own needs them, and
  Python reads only those already there, so setup stopped with "certificate verify failed". Where that is the one fault, Windows'
  own `curl.exe` is made to ask the same address, the read is made again, checked as before, and where that helped, it is said.
  Where it does not help, setup names the host, the next step and the download's size. `look` now says why it could not read
  GitHub's page about charges, and says so where it does not find self-hosted runners in that page's list (row R410).
- `uninstall --all` right after a merge no longer trusts one reading that a moved line is gone. Right after a merge GitHub can
  still give a file's old copy: it asks again after a minute. Where the two answers contradict each other it opens no pull request
  and keeps its record, which alone names each line as it was. `move` and `uninstall` also read each file again at the commit
  their pull request starts from: if it is not the text they read first, no pull request is opened, so that no line of yours is
  overwritten (row R411).
- A job on a Windows without git now gets its repository. `actions/checkout` unpacks it there with Windows' own PowerShell, which
  makes no path longer than Windows' old limits, and this tool's folder was so long that a repository of two files failed. The folder
  is now as short as the one GitHub's own page suggests, and `look` names a file whose path would still be too long (row R412).
- `uninstall` on Windows takes away the folder that Windows keeps for the runner's own account too, with what jobs left in
  it, and names it before you agree. It takes that one folder and no other; what it could not read or delete it names, and
  then it does not say that this tool is off this computer (row R413).
- On Windows the computer's built-in Administrator account is no longer taken for a stranger. Windows writes that account as two
  letters in a folder's list, and the tool read a folder it had just made as not its own, where setup stops (row R414).

Every row built for 0.2.0 in `PROMISES.json` has its test, and says whether, where and how it was seen on a real
machine. Seen, as its row says: R295, R361, R374, R373, R372, R377, R316, R388, R407, R410, R411, R412. Not seen yet on a real machine, held by their
tests only: R284, R285, R286, R287, R288, R297, R303, R304, R305, R308, R318, R319, R320, R321, R322, R323,
R324, R325, R326, R327, R328, R329, R331, R311, R335, R336, R337, R338, R339, R343, R344, R348, R349, R358, R376,
R375, R378, R382, R383, R385, R386, R387, R389, R390, R391, R393, R394, R395, R396, R397, R398, R399, R401,
R403, R404, R405, R392, R409, R413, R414. Of the rows 0.1.7 listed as not seen yet, these were seen since,
each as its row says: R341, R360, R384.

## 0.1.7 (2026-12-26)

`status` ends with one line you can trust: GREEN, RED with why, or could not be read.

If a runner is set up on your computer already, say `minions setup OWNER/REPO` to your agent once for each repository
after this update (in a terminal of your own: `python3 -I`, the path of `minions.py`, then `setup OWNER/REPO`): the
watch runs a copy of this tool that setup writes. It does not touch the runner, its service or a job that runs.

- A runner's settings file (`.env`) that `uninstall` or `setup` keeps for you is named by its path and its number of
  lines only. Every version before wrote what it took for the names of its variables, on the screen and in the
  journal, and the last line of a key of several lines could be among them. `uninstall` names each such line an
  earlier version left in the journal, by its file and its number, and leaves it to you to take out (row R369). If you
  uninstalled an earlier version, or ran its setup again after one that was cut, look for the line with `kept-env-` in
  `~/.minions/journal.log` and in `~/repo-minions-record/journal.log` before you share either.
- The last line of `status` is the outcome. GREEN: each job that asks for this computer is taken within 30 minutes.
  RED: each job that waits longer, and what it waits behind; each job GitHub cancelled in the last day after it waited
  24 hours; or, where no job waits, what would keep the next one from landing here, such as a runner that GitHub shows
  offline, a stopped service, a label that is gone or a watch that does not run. A part that was not read is never
  GREEN. A script reads the same from the exit code: 5 for RED and 6 for not read, where no other line sets one
  (row R340).
- `status` sees it when GitHub stops starting your jobs. It names the last finished run that GitHub did not start, with
  the next step, and reads whether GitHub Actions is turned on for each moved repository (row R333).
- After the computer's clock is changed, `status` says that the clock changed and when the next pass comes. Before, it
  could say that the watch ran "-N min ago", or that it was not running (row R334).
- A failed job is no longer passed over when GitHub's notes on it could not be read. For some jobs only those notes say
  that a restart, a sleep or a stopped service cut the job. `status` now names such a job, says that the notes could not
  be read and why, and reads them again at the next passes; after 12 tries, about an hour, it says that the job may have
  been cut here and that you can run it again. Before, it said nothing and never asked again. Seen with a stand-in for
  GitHub, not from GitHub itself (row R345).
- When GitHub refuses to start one workflow file of yours, `look` and `status` say so and name the file. Before, `look`
  called it your account's setting or billing, and `setup` stopped. A run under an account's billing lock is still said
  as the account's (row R346).
- On a computer that 0.1.6 set up, `setup` of this version puts its job hooks in the place of 0.1.6's, as the step
  above asks. A test build of this version, never released, called 0.1.6's start hook a stranger's and stopped there;
  this version knows the last release's hooks, and a test reads them from that release's own code (row R359). A first
  setup now also keeps the record of the hooks it wrote, so that the next version knows them as well (row R360).
- `look` says that a job can read no Actions secrets only where GitHub gave each list it asks for. Before, a 404 for the
  list of environments was taken for none; it is now said as could not be read. Seen with a stand-in for GitHub, not
  from GitHub itself (row R350).
- After a start test, a delete that GitHub refused is no longer said as done. Where GitHub also gave no clear answer
  when asked whether the branch or the run is gone, the line says what GitHub answered to the delete, and where to
  look. The same holds for `look OWNER/REPO --delete-start-test-runs`. Seen with a stand-in, not from GitHub itself
  (row R351).
- GitHub's answers are read as UTF-8 on every computer, whatever its character set. Before, with a GBK or Big5 language
  setting, one run with Chinese characters and a quotation mark in its title made the whole list unreadable. A character
  that your terminal cannot show is printed as a question mark, and no longer ends the command (row R354).
- On Linux, the check that refuses a public repository's jobs reads GitHub's event file the same in every language
  setting. Before, where the computer's system-wide `LC_CTYPE` or `LC_ALL` was not a UTF-8 one, an ordinary commit
  message could make the file unreadable for it, and it could miss that the repository is public until the watch next
  read the repository. Seen on files made for it, not in a whole job on a runner (row R352).
- The recorded GitHub answers among this project's tests hold no token any more. Two of them held short-lived tokens
  from a private test repository of ours, in every release up to 0.1.6; GitHub refused all 14 when they were tried on
  20 December 2026. If you ever set `MINIONS_RECORD`, the file it wrote can hold such tokens for your own private
  repository: do not share it. From this version on they are blanked before the file is written, and only you can read
  the file (row R347).
- On Windows, with the plugin installed, the first session with a person in it says once that this version does not
  run on Windows yet, and where it does. Before, a session there said nothing (row R342). That line says what the
  plugin keeps there: it sets nothing up and writes nothing but one note in its own data folder, so that the line is
  said once (row R357).
- Known: on Windows, a line the tool's parser refuses (no command, an unknown command or option, a command without the
  repository it needs or with one it does not take) gets the usage text and exit code 64 before the Windows stop.
  Nothing is changed either way. Due 0.2.0 (row R358).
- Known: where Claude Code's updates are switched off by an environment variable or by a company's settings, setup
  still names `--updates-on`. It cannot help there; setup then says why and changes nothing. Due 0.2.0.
- This project's checks on GitHub are red for a fault only, and list on every run what is owed to a later version, by
  its row. The job that runs the whole suite on Windows could fail without the run being red; it no longer can
  (row R341).
- One test of this project, of an admin step, once found a copy of the record missing and ended in an error that did not
  say why (seen once, with Python 3.10; its cause is not read). It now says why before it reads the copy (row R355).
- When GitHub's list of runners to download comes back empty, setup no longer says there is no runner of GitHub's for
  this computer and no step to take. It says the list names no computer at all, so this is GitHub's answer for that
  repository; nothing was downloaded; run setup again later, and if it stops the same way, open an issue
  here. The same words had stood since 0.1.2; seen once on a test repository of ours (row R356).
- `status` says whether Claude Code updates this skill by itself: on, off, or could not be read, with the file or the
  variable that says so. Where updates are off it names the one step that switches them on; it changes nothing itself.
  Before, nothing on your computer told you that you keep the version you installed (row R367).
- `setup OWNER/REPO --updates-on` switches on Claude Code's own updates for the catalog this skill came from,
  as the last step of a setup that ended well. Without that word setup leaves your updates as they are and says so. It
  writes that one setting in your own Claude Code settings file, after a copy of it, never in a file your company
  manages and never for another catalog. It counts for every plugin from that catalog (row R368). `uninstall --all`
  switches updates off again, as they were before setup, and then says whether they are on, as read. Claude Code keeps
  a copy of the word in a list of its own and goes on by it, so where no word stood in your settings before,
  `uninstall --all` leaves `"autoUpdate": false` there and says why. Where another plugin from the same catalog is
  installed, or Claude Code's list of plugins could not be read, it leaves updates on and names the one step that
  switches them off (row R371).
- When GitHub's limit on calls is spent, the line that says so no longer names a most for a job that a job can pass. It
  said "at most 2 more for each job that ends here"; a job that failed can cost more. It now says "a few more" (row
  R370).
- The record says that a runner is held only once GitHub lists it as held. When GitHub refused a hold (for `drain`, for
  low disk or on battery), every version before still said held, the watch did not ask again though its line said that
  it would, and jobs went on landing. Now the watch asks again at its next pass. Where GitHub's answer could not be
  read, the line says that the runner may be held, and the next pass that reads GitHub's list settles it. `doctor` says
  held from GitHub's list only, and names a record that says otherwise (row R379).
- A hold that `drain --restart` takes ends after the restart also when that command stopped part-way, at a refusal of
  GitHub's or while a job still ran. Before, the runners it had held by then stayed held until you ran `resume`, and
  their jobs waited. Where it stops, it now names the runners that are held already and the `resume` line for each (row
  R380).
- What `resume` says of a hold is now so. When GitHub answers an error, it reads GitHub's list again before it says that
  the runner is still held; where the list cannot be read, it says that the runner may be held or free. On battery it
  says that the hold lifts by itself only where the watch will lift it; everywhere else it says to plug the computer in
  and run the same command again (row R381).

Every row built for 0.1.7 in `PROMISES.json` has its test, and says whether, where and how it was seen on a real
machine. Seen, as its row says: R333, R334, R340, R342, R345, R346, R347, R350, R351, R352, R354, R355, R356, R357,
R359, R367, R368, R369, R370, R379, R380, R381, R371. Not seen yet on a real machine, held by their tests only: R341,
R360, R384. Of the rows 0.1.6 listed as not seen yet, these were seen since, each as its row says: R291, R292, R293,
R294, R298, R300, R301, R302, R306, R307, R309, R310, R313, R330, R332, R353, R362, R363, R364, R365.

## 0.1.6 (2026-12-24)

If a runner is set up on your computer already, run `minions setup OWNER/REPO` once for each repository after this
update: the job hooks are files that setup writes, and this version's do more. It does not touch the runner, its service
or a job that runs.

- If you uninstalled 0.1.5 or older, or ran its setup again after one that was cut: look in `~/repo-minions-record` for
  a file whose name starts `kept-env-` before you share or back up that folder. It is a runner's settings file that was
  kept for you, with your own lines, and such a line can be a key or a password. The folder's README.txt and our README
  said that nothing secret is in there, which was false in every version since 0.1.0. Both now say what can be there, and
  so does uninstall's last line (row R362).
- Nothing that somebody mounted is deleted. After a job, the job hook leaves a disk or a folder that is mounted inside
  the job's work folder alone and says so, and where it cannot read what is mounted it empties nothing and says that.
  Before, a folder of yours that was mounted there could lose its files (row R306). Uninstall reads what is mounted
  before it asks, and again right before each delete; where something is mounted, or that cannot be read, it stops,
  deletes nothing there and names the step that takes the mount away (row R309).
- The job hook says "this job's work folder was emptied" only after it read the folder empty. What stays is said, with
  where, how much at least, and what to do. It also opens folders that a job closed to its own user, as Go's module
  store does (row R306).
- `setup` on a computer that is set up already puts this version's job hooks in the place of the old ones, and `status`
  says when they are an older version's. A hook this tool did not write is left and said (row R307). This is read in
  the code and held by its tests; it was not yet seen on a machine.
- The lines this tool prints to delete the runner's user no longer hold `-r`, which deletes its home with everything in
  it. The line to delete a home that uninstall left says that your own files in it go too, and names the list to read
  first (row R309).
- `uninstall --all` keeps its record when GitHub did not take the pull request that puts your moved jobs back. Before,
  it deleted the record, the only place on your computer that names each line as it was, and "run the same command
  again" then opened nothing (row R313).
- After `uninstall --all --delete-record` the tool no longer says that it did not write its own list, `left-behind.txt`
  (row R310).
- A Claude Code session on your computer says one line at its start when something needs you: the watch is stopped, its
  copy is older than this skill, a newer release is out, or a unit or a limit is not as setup wrote it. When all is well
  it says nothing (rows R291, R292, R293, R294). A unit or a limit the watch could not read is said as not read, and
  never taken for unchanged; `status` marks what it leaves to `doctor` as warn, never ok (row R294).
- In the first minutes after your computer starts, `status` says that the watch's first pass is still to come, and no
  longer that the watch is not running (row R298).
- An answer from GitHub that arrives cut off or cannot be read is said to be not read. Before, so in every version since
  0.1.0, it could be taken for an empty list: a runner or a run could be said not to be there, and `uninstall` could end,
  and delete its record, while the runner was still on GitHub's list. If you uninstalled an earlier version, look once
  at the repository's Settings, Actions, Runners, and remove a runner of this computer that is still listed. It was read
  in the code and made to happen in tests; a real connection that ends inside an answer was not seen (row R353).
- An admin step is never cut at a time limit. At the limit the tool stops waiting, says so, and the next command knows
  that the step may still be at work (row R300). Closing the terminal does not end such a step either, unless it is
  asking you something at that terminal, as sudo does for your password; the tool's line says that closing the terminal
  may not end it. No admin step waits on a question you cannot see (row R302).
- Setup writes down what it is about to make before it makes it, so a setup that was cut knows its own user and packages
  on the next run (row R301).
- Each job hook ends well when GitHub's runner starts it, as it does, with `bash -e -o pipefail`, whatever its own reads
  and deletes answer, and says in the job's log what it could not do. In 0.1.5 and earlier, after a job that was cut
  midway, the start hook refused every later job before its steps with no words; and when the runner's own user could
  not delete something in the work folder, the end hook stopped before its words, GitHub marked the job failed and the
  folder was not emptied. Both were read in the code and made to happen in tests; neither was yet seen on a machine
  (row R332).
- On Windows, every command and the session hook now say that this version does not run there yet without starting any
  program first. 0.1.5 asked Python's platform module before that stop, and that module can start cmd.exe; with ComSpec
  set to a bare name, a program called cmd.exe in the folder you typed the command in ran, with your rights (row R312).
- The README and the skill give the clone as two lines, `cd ~` and then the clone, which Windows PowerShell 5.1 runs as
  written (row R314). On Windows every line they give that starts `py` comes after `cd ~`, and the README says to type
  them in PowerShell, in your home folder, and why (row R315).
- Where the pages say why `py` leads on Windows, they say both ways `python` and `python3` were seen to answer, the
  Microsoft Store's stand-in or not recognized at all, and that the next step is the same either way (row R330).
- The release's tag is lightweight, so cloning it prints no "is not a commit!" warning (row R317).
- Corrected: the README said that the check every 5 minutes spends one GitHub call for each job that has ended. One that
  failed costs two, or three when `status` can say why it was stopped (row R363).
- Corrected: the README's and the skill's list of what the tool uses in your home folder names the note that the line at
  a session's start keeps, in the folder Claude Code gives the plugin for its data (row R364).
- The README's install steps say that Claude Code does not update this plugin by itself until you switch that on, and give
  the one step. If you installed an earlier version as a plugin, automatic updates are most likely off for it (row R365).
- On Windows, where `py` is not recognized, the README and the skill say to look for a Python under the name `python`
  before installing one. Before, they said to install Python on a computer that could have it (row R366).
- The README says what the check every 5 minutes does and that it cannot start a runner that stopped, names the runner's
  own dependency script among what your admin password is used for, and says that this project is not made or endorsed by
  Anthropic.
- Corrected: the README named Claude Code 2.1.330 as the only version that followed the skill from a cold start. The last
  of those walks, on 2026-11-23, ran on 2.1.331, read from the session's own record; the 0.1.0 entry below has the same
  slip and stays as released.
- R252's test does not run on Windows yet; it was written as if it did (R287, 0.2.0).
- The README says plainly that on Windows no promise of this project is checked by its tests yet; that check comes
  with Windows support in 0.2.0 (row R288).
- Not yet, due 0.1.7: `status` does not yet see it when GitHub stops starting your jobs after setup, by a billing lock
  on the account or GitHub Actions turned off for the repository: it can say all is well while no job of yours runs.
  Until 0.1.7 (row R333): if your jobs stop running, run `look OWNER/REPO`; when GitHub did not start the last finished
  run, it says so. With Actions turned off no workflow runs at all, and `look` does not see that either: the
  repository's Settings, under Actions, on GitHub, shows it.
- Not yet, due 0.1.7 (row R334, issue #582): after this computer's clock is changed (a day forward or back), status
  can say the watch ran "-N min ago" or that it is not running, for up to 5 minutes, until its next pass. Run status
  again after 5 minutes.
- Known, due 0.1.8 (row R374, issue #623; so in every version since 0.1.0): if `look` or `setup` says that GitHub could
  not be asked, with "API rate limit exceeded" or "HTTP 429" in the line, wait up to an hour and run it again; nothing on
  your computer needs a change.
- Known, due 0.1.8 (row R377, issue #626; so in every version since 0.1.0): where a line of this tool says "HTTP 0", it
  read no answer from GitHub, which never gives that number. The cause can be GitHub's side, or your own network or
  proxy: check those and https://www.githubstatus.com, then run the same command again. The words around it, such as
  that GitHub refused a change or did not remove the runner, were not read from GitHub then.
- Known, due 0.1.8 (row R378, issue #627; so in every version since 0.1.0): if GitHub gives no answer at the one moment
  `setup` asks it for a registration token, `setup` stops half-way and says what it left on your computer. Run the same
  `setup` command again: it goes on from there.
- Known, due 0.1.7 (row R346, issue #594; so in every version since 0.1.0): if GitHub refuses to start one workflow
  file of yours (seen with a file that calls another workflow which asks for more than the file allows it) and that was
  the last run to finish, `look` says that this is the account's or repository's setting or billing, and `setup` then
  stops. That can be false: your other workflows may run. `look OWNER/REPO --start-test` tells the two apart: it pushes
  a temporary branch with one small workflow file, sees whether GitHub starts it, and deletes the branch again.
- Known, to be cured in 0.1.7, planned for 2026-12-26 (row R350, issue #598; so in every version since 0.1.0): `look`
  says "no Actions secrets a job of this repository can read" also where GitHub answered 404 for the list of
  environments. Look at the repository's Settings, Environments page on GitHub.
- Known, to be cured in 0.1.7, planned for 2026-12-26 (row R351, issue #599; so in every version since 0.1.0): after a
  start test, "deleted ..., but GitHub gave no clear answer when asked whether it is gone" can stand where GitHub
  refused the delete; since 0.1.3 also after `look OWNER/REPO --delete-start-test-runs`. Look at the repository's
  Actions and branches pages on GitHub.
- Known, to be cured in 0.1.7, planned for 2026-12-26 (row R352, issue #601): on a Linux computer whose system-wide
  `LC_CTYPE` or `LC_ALL` is not a UTF-8 one, the check that refuses jobs from a public repository can miss that it is
  public, until the watch next reads the repository. Until then set that one (both, where both are set) to a UTF-8
  value on the computer that runs your jobs, and restart it.
- Known, to be cured in 0.1.7, planned for 2026-12-26 (rows R379 and R381, issues #628 and #630; so in every version
  since 0.1.0): when GitHub refuses a hold of the runner (for `drain`, for low disk or on battery) or does not answer,
  our record still says held, the watch does not ask again, and jobs go on landing here. `status` says "held for" only
  when GitHub lists the runner as held. Where it does not, and jobs should wait, run `drain OWNER/REPO`, which asks
  GitHub again, and `resume OWNER/REPO` when it is over. When GitHub answers an error to `resume`, its line "the
  runner is still held" can be false too; `status` says how it is. On battery, `resume` says that any hold lifts by
  itself once the computer is plugged in; after a `drain` it does not: plug it in and run `resume` again.
- Known, to be cured in 0.1.7, planned for 2026-12-26 (row R380, issue #629; so in every version since 0.1.0): when
  `drain --restart` stopped at a refusal of GitHub's, or ended while a job still ran, and the computer was restarted
  without it being run again, the runners it had held stay held, and their jobs wait. Run it again until it says "safe
  to restart now". After such a restart, `status` names each runner that is held; `resume OWNER/REPO` lets its jobs land
  again.

Every row built for 0.1.6 in `PROMISES.json` has its test, and says whether, where and how it was seen on a real
machine. R295, due in this version, is filed and not built; its row says what it is. Seen: R312 on a Windows 11 laptop,
R315 on a stock Windows 11 computer. Not seen yet on a real machine, held by their tests only: R291, R292, R293, R294,
R298, R300, R301, R302, R306, R307, R309, R310, R313, R314, R317, R330, R332,
R353, R362, R363, R364, R365.

## 0.1.5 (2026-12-13)

The tool names a program that was late, and the Windows lines of the README and the skill are the ones we walked.
Thirteen rows due in this version; how each was seen, or what it still waits for, is in its row in `PROMISES.json`.

- A program that did not answer in time is named in the tool's own words, with the time limit: "systemctl did not answer
  in time (no answer within 20 seconds)". Where it was asked to do something, the line adds that it may still have been
  done. Lines that stated a fact from a late read now say that it was not read: setup, for one, said "a unit named X is
  already on this computer" when the look for its file had not ended in time (row R267).
- On a Mac, or a Linux without systemd that this tool did not set up, every command now stops as its first act, as on
  Windows: one line says that this version sets up Linux with systemd only, that nothing was set up or changed, and what
  you need: a computer you own, running Linux with systemd. Before, `look` asked there for a yes to a start test, which
  pushes a branch to your repository, for a setup that could only stop, and `status` named `setup` as the next step.
  `--help` still answers. macOS comes in a later version (rows R271, R299).
- Where systemd did not give its list of units, uninstall's closing census no longer says "runner services: none"; it
  says the list could not be read, with why (row R272).
- On Windows, the README and the skill start the tool with `py -3 -I`, each line with the variable that stops Python's
  install manager from installing a Python unasked. They say what to do when only the Microsoft Store's stand-in
  answers, when `py` is not found, and when Git is there and not found by name (rows R280, R281).
- Every `python3` line a person on Windows can meet says that it is for Linux: there, a `python3` line whose file is
  missing can make the install manager install a Python by itself (row R281).
- The README says what to do when Claude Code's native installer on Windows leaves `claude` off the path (row R290),
  which of this project's tests run on Windows, and that each test that waits for Windows support is skipped there by
  its name (row R289).
- The README said that `status` does not read the watch's timer. It does, each time it runs; the README now says so,
  and says what remains: nothing tells you before you run `status` (row R296).
- The test gate: a row that still owes proof is not called proven (row R184); a system that refuses the new session is
  named with its file, and the rest goes on (row R282); a gate stopped by hand ends what it started (row R283); a test
  that fails part-way leaves no child and no socket open (row R270). CI now reads the line for a Python below 3.10 on
  Linux with a real Python 3.9, since on a Mac another line comes first (row R268).
- Known, 2026-12-13: your own files in `/home/minions-runner` can be deleted by a line this tool prints. `uninstall --all` leaves what is in that folder and does not belong to the runner's user, and says that the folder stays. But `sudo rm -rf --one-file-system /home/minions-runner` and `sudo userdel -r minions-runner`, which a later command can give you as your next step, delete the whole folder, your files too, and do not say so. Before you type one of them, read the list of what uninstall left, `~/repo-minions-record/left-behind.txt`, if it is there, look in the folder with `sudo ls -A /home/minions-runner`, and move out what you want to keep. Due 0.1.6 (row R309).
- Known, 2026-12-13: if you have mounted a disk or a folder inside a runner's work folder, the files in it can be deleted after a job: take the mount away first. Do the same for anything mounted under `/home/minions-runner` before `uninstall`, and before you type one of two lines this tool can print, `sudo userdel -r minions-runner` and `sudo rm -rf --one-file-system /home/minions-runner`: `uninstall` deletes what a job made in a mounted folder of the same disk, `rm` deletes everything in such a folder, and `userdel -r` can delete everything in it, and on another disk mounted there too. `findmnt -rno TARGET | grep /home/minions-runner/` lists what is mounted there. If it prints a folder, take it away with `sudo umount` and that folder's name first. If it prints an error, do not go on. After each job the tool empties that job's work folder, and it goes into what is mounted there and deletes what the runner's user may delete. The tool itself never mounts anything there. The job's log can also say "this job's work folder was emptied" when files stayed: files of another user (a container that a job started can leave them, where you gave the runner's user that right), a folder the job closed to itself, or a file that a program of the job was still writing. The next job of that repository can then meet them. To empty the work folders yourself: run `drain OWNER/REPO` for each repository that has a runner on this computer and wait until each says `drained`, because the step below deletes a running job's files too; then run `T=$(findmnt -rno TARGET) && ! printf '%s\n' "$T" | grep /_work && sudo find /home/minions-runner/runners -xdev -path '*/_work/*' -delete`, then `resume OWNER/REPO` for each. If the step prints a folder, something is mounted there and nothing was deleted: take it away with `sudo umount` and that folder's name, and run the step again. Due 0.1.6 (rows R306, R309).
- Known, 2026-12-13: in the first minutes after your computer starts, `status` can say that the watch is not running when its first pass is only not due yet. It says so first, as a stop ("the watch is not running, so the job hook here refuses each job before its first step"), while further down the same answer the watch's timer reads active and enabled. This comes when the computer was off for more than 15 minutes: the watch's first pass comes about 2 minutes after a start, and `status` goes by the last one. By its code, a job that lands then is not refused for it: it waits up to 6 minutes for that pass. What to do: nothing, until the computer has been on for about four minutes; then run `status` again. If the same line is still there, the watch really is stopped: run the command the line gives (row R298, due in 0.1.6).
- Known, 2026-12-13: an admin step (`sudo`) that takes longer than its time limit, 10 minutes for nearly all of them, is not waited for to its end, and the next command of this tool does not know of it. Where the tool runs without a terminal, as when Claude runs it, the step goes on by itself; in a terminal it is cut part-way. If you press Ctrl-C or close the terminal while the tool waits for an admin step, that step is cut part-way too: keep the terminal open and let it finish. If a command says that a program did not answer in time, wait until that program has ended before you run another command of this tool; if it never ends, restart the computer, which ends it. Due 0.1.6 (row R300).
- Known, 2026-12-13: a setup that is cut part-way, by a closed terminal or a power cut, can leave the runner's user or a system package behind that the next run does not know as its own. It can then refuse that user, or say that no package was added. Due 0.1.6 (row R301).

## 0.1.4 (2026-12-11)

Each line says what the tool read and what this run wrote, and no more. Ten rows due in this version; how each was
seen is in its row in `PROMISES.json`.

- look's count of runner services here counts the unit files too, so a runner service that is not loaded is counted
  (yours named on `--show-names`, another person's counted, never named). Where the unit files cannot be read, the
  line says so and prints no number as if whole (row R260).
- Every call of the GitHub CLI keeps three answers apart: gh did not answer in time, gh could not be found with this
  PATH, and gh was found but could not be started. The tool's Host keeps the same three apart for every program it
  runs (row R261).
- A program that did not answer in time is never read as its answer: where its answer would lead to an act, to
  something reported gone or to a next step, the tool says the program was late, with its time limit, and does
  nothing on that answer (row R266).
- A stop that says nothing was made, changed or touched here names what this run did write on this computer: this
  tool's own record, which now keeps where gh saves its login, or which is to keep that this look stopped, so setup
  asks for a new look (row R274).
- The watch told you to log in again whenever the letters 401 appeared anywhere in its reason, even when they were
  only part of the folder where gh is kept. Now it says so only when gh says it has no login or GitHub refused the
  login (HTTP 401) (row R276).
- A job left because it asks for a GPU named the job's first label: a job on `[ubuntu-latest, gpu]` said it asks for
  a GPU (ubuntu-latest). Now it names the labels that ask for one: (gpu) (row R278).
- The lines for an ARM machine, a number of cores, a job that stays on GitHub and a job now on GitHub's own runner
  also named the job's first label. Now every line that leaves, keeps or judges a job names the labels that made
  that judgement: a job on `[ubuntu-latest, linux-arm64]` says it asks for an ARM machine (linux-arm64) (row R279).
- The test gate runs on Apple's own Python 3.9.6 with nothing written under the person's home (row R263). One job of
  this repository's CI runs on GitHub's macOS 15 image with Apple's own python3 (row R268), and the gate's tests of
  its release step pass on a Mac's own bash (row R269).

## 0.1.3 (2026-12-10)

On Windows the tool says what it does not do yet, and its words keep to what it read. Twenty rows due in this version;
how each was seen, or what it still waits for, is in its row in `PROMISES.json`.

- On Windows, every command stops at its first act and says, in its own words, that Windows is planned for 0.2.0; it
  makes nothing, on this computer or on GitHub. The README's "What you need" and the skill say, part by part, what
  works on Windows; WSL is its own world, not yet walked (row R239). There, standard output and standard error write
  UTF-8, so a name in any script comes through a pipe or a file whole (row R258).
- The README and the skill say how to reach the installed Python on Windows (`python -I`), and what to do when only
  the Microsoft Store's stand-in answers (rows R240, R245). Seen on a Windows 11 laptop's test account with that
  account's own Python; a stock Windows 11 with python.org's install manager is not walked yet.
- Every text file keeps LF line ends in every checkout, Windows included (row R241).
- A look that stops before it surveyed the computer leaves the last survey as it was, with that survey's own time
  (row R234). A later `uninstall --all` says of each thing whether this run removed it or it was gone before this run
  began (row R236).
- At its next look, the tool finds a start-test run GitHub made after its wait and names it, or removes it with your
  yes (row R257); the start test's workflow file names no time for that delete (row R259).
- Both wordings of sudo's refusal are said as not read; other words of sudo are said as could not be read, never as a
  promise not kept (row R262). A next step names only what this run met, never an act you did not do (row R265).
- Where gh does not answer in time when asked for its login, the stop says so and names the next step (row R254).
  Where a program the tool asked ran out of the tool's time limit, no stop of that run says that running it again
  changes nothing (row R264).
- Built and tested, each waiting for a report from a real machine, by the maintainer's ruling: GitHub's lists are read
  to their end within a bound the tool names, the jobs of runs under way included (row R237); every stop that puts an
  answer of GitHub's in its words reads the limit first (row R231); the plugin manifest names this version (row R247);
  the README's sentence on chat-gateway agents stands in its first 20 lines (row R250); no Claude Code hook is in what
  is released (row R251).
- This repository's CI runs on Python 3.14 and on GitHub's ubuntu-26.04 image too, and a stock Ubuntu 26.04 walked the
  README's road with its own python3 and gh (row R248). The test gate stops each test file's whole process group at
  its limit (row R249).
- Known, 2026-12-10: a program that does not answer in time can still be read as an answer in some places
  (row R266, due 0.1.4).

## 0.1.2 (2026-12-04)

What the tool says is what it read. Fourteen rows due in this version; how each was seen is in its row in `PROMISES.json`.

- The README says "Tell Claude Code", and that no other coding agent was seen by us following its steps. Its install
  section and the skill's "Before setup" begin with a step 0: an agent that its person reaches through OpenClaw, Hermes
  or another chat gateway installs nothing, changes nothing and tells the person so in one sentence (row R228).
- Where a command or `status` says who holds this tool's record, the kernel's list of locks is read again, five times at
  most and for half a second at most, before the tool says that it could not name the holder; passes of the watch that
  could name no holder are said apart (row R229).
- Four stops (look's read of the repository, resume, setup's list of runners, move's push of its branch) name GitHub's
  answer by what it was and give no cause they did not read. Where a refused pull request leaves a branch, its delete is
  read back and the line says gone, still there or not read (row R230).
- Six texts that say the hook or the watch refuses a job carry the same caveat as the others: it holds unless a job that
  already ran here switched the hook off. A computer set up before 0.1.2 keeps the old words in its hook file until
  `setup` runs again (row R232). Corrected 2026-12-13: it keeps them after that too, up to 0.1.5 (row R307).
- A command that is interrupted names only a step it wrote itself in that run (row R233).
- Jobs of a run that were not read are never taken for none, and a list of Actions secrets that was not read is never
  said to hold none; `status` says of which runs it read the jobs. Tried against a stand-in for GitHub; GitHub's refusals
  were not seen by us (row R235). A run with more jobs than one answer holds, and the jobs of a run already under way,
  are not read yet; the tool says so, and reading them is row R237, due 0.1.3.
- This repository's own release gates read the version they judge by from the tool's own line, and fail where it is not
  there; until 0.1.1 they judged by 0.0.0 (row R227).
- A line printed to a program that has stopped reading (`| head`, a closed pipe) ends with the command's own exit code
  and no traceback, for every line the tool prints: a stop, a need-you, an ok, the help and the Python floor alike.
  So does a line whose output was closed before the command started (`>&-`): a command that asked for your step
  ended with exit 1 there (row R252).
- Wherever the README, the skill or the tool says who can read or change a file, it names this computer's
  administrators beside your account or the runner user. Words only: the modes and owners the tool sets are unchanged
  (row R243).
- The README has a "Report a problem" section: where to report, what to put in a report, and that a report is public
  (row R244).
- When your GitHub login lacks the workflow permission, `look` does not ask for the start test's yes, and says the yes
  is asked once the login has it; `look --start-test` pushes nothing then and says why (row R246).
- Whatever you type before Enter, Enter is Enter: a byte that is not UTF-8 no longer reads as no answer at a wait for
  Enter (row R242).
- With no GitHub login saved on this computer at all, `look` and `setup` said your GitHub login could not be read, as
  if one were there. They now say that no GitHub login is saved on this computer for github.com, and give
  `gh auth login` as the one next step (row R255).
- The start test says only what it did with its run. Where it saw no run, it says the branch is deleted and read back
  gone, and that no run was seen, so none was deleted; a warning follows that GitHub may still make a run later on the
  deleted branch, where it waits for a machine that never comes until GitHub ends it after 24 hours, and that this
  tool does not delete it. Look's yes, the README and the skill say the run is deleted too once GitHub has made it,
  and promise no time for the delete (row R256).
- Windows is not supported yet: there this version ends in Python's own error before it does anything. It is due in
  0.1.3 (row R239).

## 0.1.1 (2026-11-28)

Five rows due in 0.1.1 were cured and each was seen on a stock Ubuntu 24.04.5 virtual machine or in this
repository's own CI; 19 more are built and tested and wait for a real report (listed on the release page); the
rest of what was planned for 0.1.1 is kept, due in no version, until a real report or a real sighting comes.
A sixth row, found by this release's own walk of the README's road on a stock machine, is cured in it (row
R224, the last line below).

- A package the runner's dependency script moves to another version is named: setup, the journal, your record
  and `uninstall --all`'s census name each one with its version before and after, beside the packages it added;
  they stay at those versions when the tool leaves. A package list that could not be read is said so (row R186).
- At a wait for you that ends with no answer read, no line says an answer came: the stop says none was read and
  nothing was changed (row R216).
- The stop for a runner settings file the runner user cannot read says what the same setup again does: it takes
  the half-made runner away, starts fresh with only this tool's lines, and keeps a copy of the file in your
  record; a line of your own is yours to add again (row R221).
- What uninstall and setup say stayed is true of this computer at that run: a runner user this tool made and
  that is no longer here is said so, and each leave that reaches its census writes its own dated section in the
  list of what stayed (row R222).
- The public tests check only shapes (a home folder, an email address, a private network address); the names
  of our own are checked in private before every push (row R159).
- This repository's own release check, built and tested: a release branch differs from main only in what names
  its version. Beside the README, the changelog and the manifest, only the tool's VERSION line, naming the
  version, and the skill's clone line, naming its tag, may differ; a pull request into a release branch is
  checked as that branch, whatever its own name (row R223).
- `move --verify` only reads: it starts nothing on GitHub. It reads every moved workflow's runs before it says
  anything of it: a finished run since the merge is taken, whoever started it, you by hand too; a run not yet
  finished is watched until the deadline; a workflow with no run is said with what starts it and with what verify
  reads (only the base branch's runs, so a run a pull request starts from a branch of another name is not among
  them); a runs list that could not be read is said as not read. This release's own walk of the README's road on
  a stock machine found that verify could start a moved workflow by hand when it did not yet see the merge's run,
  so the moved job ran a second time and no line said so; 0.1.0 has it (row R224).

## 0.1.0 (2026-11-26)

The first release. Linux with systemd; one private repository per computer. Every row due in 0.1.0 in
`PROMISES.json` has its test, and each row says whether, where and how it was seen on a real machine. They were
seen on stock virtual machines (Ubuntu 24.04.5, Ubuntu 22.04.5, Debian 12) against a private repository, with
Claude Code 2.1.330 following the skill from a cold start, last on 2026-11-23; the passages added to the README
since were not walked by an agent. Not seen yet, by name: a laptop (battery, lid, its own
sleep, a change of network); an account whose GitHub Actions start no jobs; GitHub's own removal of a runner after
14 days offline; a repository really turned public with a runner on it; GitHub's API limit running out while the
tool works; other Linux distributions, macOS and Windows. The four rows built and tested for a laptop or such an
account are due in 0.1.1, to be seen there (rows R1, R19, R45, R74).

Since those cold starts one default changed: a job that needs more memory than its cap now fails when it
reaches the cap, by name, instead of running slowly; `setup <owner/repo> --limits <processors>,<memory %>` raises
the cap (row R94).

- Root runs only what root owns (family rule 28). A job is code from anyone who can push, and nothing a job can
  write is ever run, sourced or followed by root: the service unit is the tool's own writing (GitHub's `svc.sh` no
  longer runs as root); the runner's dependency script runs from root's own checked copy of the download; every
  act in the runner user's home runs as that user; only a runner user this tool made is used or removed. Every root
  step is listed, with the mode and owner of what it creates, in `docs/root-steps.md`, and a test holds the list
  to the code (rows R127, R128, R129, R135).
- Nothing the tool makes is writable by another account, even when it is started with umask 000 (row R134).
- When the last runner goes, its user goes with everything its jobs left running or scheduled: processes, crontab,
  at jobs, linger, files in `/tmp`, `/var/tmp` and `/dev/shm`; what could not be removed is named (row R130). A
  stop ends what a job left running in the service (`KillMode=mixed`, row R131). A failed unit is not left loaded
  after uninstall (row R132).
- No line says the job hook refuses a job without saying a job that already ran here can switch that hook off; the
  watch, which runs as you, is the gate (row R133).
- A file of yours in the tool's folders, or a `minions-runner` the tool's record does not show it made, no longer
  stops `uninstall`: it stays, named in the census with why, and uninstall finishes (row R136).
- Setup says which system packages were added while the runner's own dependency script ran (read from the
  system's package list before and after it), and `uninstall --all` names them as kept: they are installed for the
  whole system, and another program may use them by then (row R139).
- No test reaches the computer it runs on: one guard, imported first by every test file, gives the tests and their
  children a temporary home and loud stand-ins for the admin, service, package, scheduling, user and login
  commands, and fails the run on any test that reaches the real ones (row R142).
- What your shell carries no longer moves the tool. Its own GitHub calls go to github.com as the login gh saved,
  for `setup` and the watch alike: a `GH_TOKEN`, `GITHUB_TOKEN` or `GH_HOST` in your shell is named and not used,
  `look` and `setup` say which account they act as, and where gh keeps its login (`GH_CONFIG_DIR`,
  `XDG_CONFIG_HOME`) is read once and used by the watch too (row R144). The runner's own configuration runs with an
  environment the tool builds by name, so your locale no longer reaches every job; jobs get `LANG=C.UTF-8`
  (row R143). Before a tag, one round runs on a machine set up as a person's is, listed in `tests/lived-in.md`
  (row R145).
- A network blip no longer reads as "log in again": whether gh's login works is read in three answers (logged in;
  no saved login, or GitHub refuses it; could not be read, which says to run the same command again), from GitHub's
  own answer rather than `gh auth status`'s exit, which differs between gh versions (row R146). The watch starts the
  tool with `python3 -I`, so nothing in your own Python site-packages runs in it (row R147).
- `setup` again after either form of `uninstall` is walked by a test: it decides by what is there now, ends on its own
  check of both sides, and the commands after it work (row R149).
- A restart lifts only the hold `drain --restart` itself set: a runner you held before it stays held, `resume` or
  `uninstall` of a repository ends its restart hold, and `drain REPO` makes the hold yours (row R154).
- `setup` reads whether systemd runs this computer before it makes anything: in a container, or in Linux inside
  Windows without systemd, it stops having changed nothing here or on GitHub, and `look` says so first. A setup that
  stops after its first step names what it left and the next step (`setup` again finishes it, `uninstall` takes it
  away), and `status` says such a setup as cut part-way (row R155).
- A GitHub login that gh keeps only in a keyring (as on a desktop) cannot be read by the check every 5 minutes, which
  runs when nobody is logged in. `look` and `setup` read the login as that check will, before anything is made, and
  stop with where it is kept, the one step (`gh auth login --insecure-storage`) and what that step means for the
  login. Every GitHub call of the tool is read that way; no answer to a call sent without a login is read as
  anything, and the watch and `status` say each reason by its kind: no login, a repository not there for this
  login, or no answer (row R160).
- A stop before setup's first write makes nothing: on a computer that has never held the tool's record, a `look`
  that stops, or that ends at a step of the person's, keeps no record of itself, and where gh keeps its login is
  written down only once the login reads have passed. Those stops say "this tool made nothing": gh writes files of
  its own in a home where it never ran, and the tool does not claim them (row R160).
- A GitHub CLI with no `auth token` command (gh 2.4.0, Ubuntu 22.04's own) has its login read from gh's own file,
  and no file there is no login yet, with the login step; before, `look` stopped there on every such computer.
  A person who has never logged in is told that gh has no login saved here yet, or that it may have none, never
  that where gh keeps it could not be read.
  Only the answer seen from that gh is taken for it, and a
  stop on gh's answer about the login says gh's own words on standard error and nothing of what it wrote on
  standard output, where a token comes when the call works; before, such a stop quoted that output's last
  lines, holding back only a line shaped like a GitHub token (row R204).
- A record of what the tool made that could not be read (empty, cut short, not its format, unreadable) is never
  taken for an empty one or written over, by any command or by the watch's timer: every command stops before it
  changes anything, naming the file and why. Before, the watch wrote a new record over it without the runners,
  and `uninstall` then said there was nothing to uninstall, with the runner still there. The record now has a
  second copy beside it; the one step back is `restore`, a new command, which keeps the file that could not be
  read under a dated name and puts the copy in its place; when no copy reads, the stop says so and names the
  README's list of what the tool makes on a computer (row R205).
- With the record removed and its second copy still there, no command run by hand takes the computer for one
  where the tool made nothing: each stops before it changes or asks anything and says the record was removed while
  the tool's parts stay, with `restore` as its step when the copy reads. Before, `doctor` and `uninstall` of a
  repository said there was nothing to check or uninstall, `status` sent the person to `setup`, and `uninstall
  --all` took the watch off, with the runner still serving. `uninstall --all` deletes the copy before the record,
  so a cut between its last removals never leaves that state (row R205).
- `setup` never writes over a runner `.env` it could not read; it stops, names the file, and gives one step that
  keeps the file's lines. Before, such a file was written over with only the tool's own lines (row R206).
- The tool's own commands and its watch take turns with its record: a command that changes it holds one lock
  from its first read to its end. A command run by hand waits up to a minute for another, then stops and names
  it (only the process that holds the lock, never one that only has its file open); the watch never waits, and a pass that finds the record held is skipped and said. Before, two at the
  same time could undo each other's changes, lose an entry, or leave the record unreadable; seen in a stand-in
  trial with two processes writing in a tight loop, not on a real machine. No wait for a person is inside the
  hold: at a prompt, at the admin password and while a command waits for a running job, the lock is let go, and
  after the answer the command takes it again and reads the record afresh; when what the person was shown has
  changed meanwhile, it says so and asks again. The watch pass `setup` starts and waits for is handed `setup`'s
  own lock and is never skipped; a pass ends within 4 minutes. A command whose hold made the watch skip a pass
  says so at its end. The watch never takes its record, or the folder of its record and lock, for a fresh home
  when it is not there: it makes nothing, says so at each pass, and `restore` puts a copy that reads back in its
  place. `status --rerun` asks GitHub nothing while another of the tool's commands holds the record: it names
  that command, says the job was not run again, and gives the same command again (row R208).
- No road of the tool deletes a runner's `.env` that is not as the tool left it. `uninstall`, and `setup` run
  again after a setup that was cut short, read the file before the runner's folder goes; a file with lines
  added after setup wrote it is kept in `~/repo-minions-record/`, readable by its owner only, and named by path
  with its count of lines, never its lines. A line already in the file when setup wrote it is part of what
  setup left and goes with the folder. Where it cannot be kept and compared, the file and its folder stay, named, and
  `setup` gives the step that ends that stop for its kind (for the person's own file: move it, never remove it).
  `uninstall --delete-record` names the kept files before the word is typed. Before, those lines were deleted
  with the folder and nothing was said (row R209).
- On a computer that holds what carries the tool's own names (its runner user, a runner service of its naming
  form, their folders) and no record of the tool here names it, no line says the tool did not make it or that it
  is yours: each says what was read. `status`, `doctor`, `drain`, `resume`, `uninstall` of a repository and `setup`
  stop before any change, naming whether that service runs now and starts at a restart, the repository its name
  carries (GitHub may still list a runner for it), the README's list of what the tool makes on a computer and where
  GitHub lists runners. A read that did not answer is said, never taken for none. No step deletes the runner user
  while such a service is here or a process of that user runs. `uninstall --all` stops before any change while such
  a service runs, starts at a restart, or could not be read, with one step that switches it off and keeps it off,
  and says that it is another account's if another account set the tool up; with it off, the leave goes on and
  names it. It ends saying the tool is off only when nothing of its names can still run; otherwise it says what can,
  and exits 1. Before, `status` sent the person to `setup`, whose step deleted a user whose runner was running, and
  `uninstall --all` took the watch from that runner and ended "off this computer" (row R210).
- Nothing the tool writes names a folder inside Claude Code's plugin cache. Run from the plugin, `setup` keeps the
  path of Claude Code's own list of plugins and the plugin's name, never its version folder, and the tool says the
  skill was removed from Claude Code only when that list was read and names it nowhere: an update of the plugin says
  nothing, and a list that is not there, or that holds the plugin with no row as Claude Code writes one, is said as
  not read. Claude Code's own `plugin uninstall` takes the plugin off that list and leaves its folder; the census
  says so, and the tool touches neither. A test reads everything setup writes for such a path
  (row R161).
- `setup` and `uninstall` are yours to run, in your own terminal: each first shows you what you must read before
  anything changes (setup: eleven lines, twelve on a laptop, one sentence each) and goes on only when you press
  Enter. Run where nobody can press a key, as in an agent's shell, they change nothing and print the exact line for
  you (G7.15, row R112).
- Every block of lines for you that an agent passes on comes between a head and a foot line saying, in the tool's
  own output, that it goes to you whole and word for word (G7.16, row R113).
- The move pull request opens with move's own lines about waiting checks, restarts and sleep, and a job's tools, so
  you read them on the page where you decide to merge (G7.17, row R116).
- `move --verify` counts a moved job that ran on another computer of yours with this tool's runner, and names it; a
  runner it cannot identify is said as such (G3.7, row R114).
- After `uninstall --all` the census names the folder the skill was downloaded into: still there and yours to keep
  or delete, or gone (G6.13, row R117). The skill says an agent never deletes, or offers to delete, what uninstall
  kept (G8.18, row R115), and never looks into your keys or saved logins (G8.17, row R110).
- `status` names a job stopped at the memory cap, cut, or refused by its workflow file and its own name as well
  as the run; when it cannot read the workflow, it says so (G5.18, row R118).
- In your home folder the skill uses only the places it names (the clone, the GitHub CLI's own login, `~/.minions`,
  and after leaving, your record) and changes no other file of yours; before each release a stock machine's whole
  home is listed before and after setup, a real job and uninstall, and any change outside those places stops the
  release (G6.14, row R119).
- Setup tells the watch's first pass from the one before by a count of passes, not by the time, so a pass in the
  same second as the last one is no longer said as "wrote nothing" (G5.19, row R120).
- Installing the plugin is Claude Code's own act: it writes only Claude Code's plugin places, and the skill makes
  nothing until you ask it to set runners up (G6.14, row R121).
- Each line for you is said where it matters: before setup, before the merge, when status names a job the memory
  cap stopped (G7.14, row R111). The cost line points to GitHub's own page and claims nothing (G7.13, row R109).
- Every system command the tool prints for you is one that was run exactly as printed on that kind of system; the
  tool lists them. Off Debian and Ubuntu, the GitHub CLI's install line names no command, only where to read. Lines
  name this computer's values instead of placeholders (G8.16, row R108).
- CI: a newer push to a pull request cancels its older runs.
- After Claude Code's own `plugin uninstall`, `status` says Claude Code's own list no longer names the skill, that the
  runner and its watch go on taking your jobs, and the one command that takes them off; the watch writes it into
  its journal once (G6.12, row R107).
- `look` counts your own containers and other runner services and names them only on `look <owner/repo>
  --show-names`; `uninstall`'s census counts your own runner services. Their names may be your projects, and an
  agent keeps what it reads (G1.16, row R106).
- `setup <owner/repo>` on a runner already set up here puts this version's copy of the tool in place for the watch
  and touches nothing else. It stopped with "exists already", so the step `doctor` and `status` name for an older
  copy did nothing (G4.10, row R101).
- `status` says when GitHub last handed this runner a job, or that it has not yet, and that a job GitHub does not
  hand over (a schedule there can be late, or not come) is on GitHub's side (G5.17, row R105).
- The skill has evals, in the skill-creator layout (`skills/repo-minions/evals/evals.json`): the cold-start runs
  written as cases, each with the sentence the agent is given, what the person must be told and what must not
  happen (G9.9, row R103).
- `uninstall` keeps your record of what the tool did on your computer: the journal of every step and each job's
  start and end move into one plain-text folder you own, `~/repo-minions-record`, and the census names it last.
  Nothing of the tool is left installed or running. `uninstall --all --delete-record` deletes the record too, once
  you type delete at your own terminal. Before, `uninstall --all` deleted that record (G6.10, INV6, row R99).
- The skill says what keeps running after Claude Code's own `plugin uninstall` (the runner, the watch, the
  limits: they do your jobs) and the one command that takes them off, run from the copy setup installed. A test
  runs `uninstall --all` from that copy alone, to the end (G6.11, row R100).
- `doctor` and `status` say when the watch runs a different version of the tool than the one you run, which is
  older, and the one step that puts this version's copy in place. After an update of the skill, the watch went on
  running the old copy with nothing said (G4.10, row R101).
- `look`'s block for the person carries only what the person must hear: no promise about a later version, no
  "(seen)", and the tools line says only what to do. A test holds a bound on the block so it cannot grow back. In a
  cold start the smallest model kept every line in meaning but lost three such clauses (G7.12, row R104).
- `uninstall --all` prints the census last, and the census names this tool's state folder.
- `look`'s block for the person also says what a job too big for the memory cap does, and that a job has only the
  tools installed on this computer. In a cold start these were in the README only and did not reach the person
  (G7.10, row R98).
- `look` reads the login's scopes from GitHub's own answer where the GitHub CLI does not print them (gh 2.4.0,
  Ubuntu 22.04's); it said it could not read them (G1.3, row R97).
- Below Python 3.10 every command stops before any step, saying the version found and that this version runs on
  Ubuntu 22.04 or newer and Debian 12 or newer. On Ubuntu 20.04 (Python 3.8) there was no check: `setup` made and
  started the runner, then failed (G8.15, row R95).
- A runner whose setup was cut before its service was recorded is stopped by the name in its own folder; the
  removal said "the service is Failed to mangle name" (G6.9, row R96).
- Memory: a job that needs more than its cap now fails when it reaches the cap, by name, instead of running
  slowly; `setup <owner/repo> --limits <processors>,<memory %>` raises the cap. Jobs get no high mark and are kept
  out of swap, where this computer holds that: `setup` reads it back from the running slice and says kept, not
  kept, or could not be read, and `doctor` tells you if it stops being held (G4.2, row R94).
- A job killed by our memory limit is said with the limit it was killed under. After a limit change, `status` said
  the new limit for a job killed under the old one (G5.14, row R93).
- `setup <owner/repo> --limits` changes the limits of a runner already set up here, in place: the slice is
  rewritten, read back from systemd and recorded, and nothing else is touched. It stopped with "exists already",
  though the line naming a job killed by the memory limit called it the one way to change the limit; that line now
  names the repository too (G7.11, row R92).
- `uninstall --all` ends a job's sleep hold left behind by a service stopped mid-job, by exact PID, and finishes.
  It stopped on "processes of minions-runner still run" with no way out, though those processes were its own.
  Any other process of the runner user is named with its name, never ended by the tool, and the line says how
  to finish (G6.8, row R91).
- The watch reads a finished job from GitHub once. It read every job in this computer's records again each
  pass (16 calls a pass with 13 jobs, about 190 an hour, against the 24 it said). The words now say the true
  spend: about 24 calls an hour, and at most 2 more for each job that ends here (G8.14, row R90).
- A kill by our memory limit ends the job's process only: the runner's service now goes on (`OOMPolicy=continue`),
  where systemd's default stopped the whole service and the runner went offline (G2.9, row R88).
- The idle-sleep hold of a job ends when the runner's service stops, or when the next job starts, as well as when the
  job ends: a service stopped mid-job left it for up to 6 hours (G4.4, row R89).
- A job held at our memory limit is named. Under a high mark (this tool's default before row R94, so on runners set
  up before it) a job that outgrows the limits is not killed: the kernel holds it at the high mark and it barely
  moves, perhaps until GitHub's own time limit. The watch now reads
  the slice's own files each pass, and after two passes `status` names the job first, with the two ways out:
  cancel it, or give jobs more memory with `setup --limits` (G5.16, row R87).
- The line naming a runner GitHub shows offline says what was read: offline at every watch pass since a time,
  and now. It said GitHub had shown it offline the whole span, though the watch reads GitHub once a pass and the
  runner may have been online between (G11.4, row R86).
- The time GitHub has shown our runner offline is counted in waking time: just after a long sleep, `status` no
  longer says a runner that is still reconnecting "has not come back". setup's and resume's both-sides check ends
  an offline record written before the runner came online (G11.4, row R85).
- `status` says "busy" only when GitHub shows the runner online and busy and a job runs here. GitHub showing it
  offline while a job runs here is said as the two sides disagreeing, as a `warn` (G5.2, row R84).
- `status` judges the watch's heartbeat by waking time. The watch's timer counts only time the computer is awake,
  so after a sleep of more than about 10 minutes `status` began with a false stop ("the watch is not running").
  Each pass now records how long the computer has slept, and `status` says it slept and that the next pass comes
  within one interval of waking time (G5.3, row R83).
- The start test's read-back asks GitHub up to three times. It says a run or branch is left only when GitHub
  still answers with it, and says GitHub gave no clear answer when it never did. Before, any answer but "not
  found" (a 504, or a deletion still finishing) was called left (G1.4, row R82).
- On a stock Debian 12: `look` reads the login's scopes also from an older GitHub CLI that prints them without
  quotes (before, it said `workflow` was missing; row R79); the computer's own local name resolution port, 5355,
  counts as upkeep, not as something live (row R80); and the skill says that installing `git` on a computer
  without it is the person's step, with its command (row R81).
- Tests: a new recorded fixture, `tests/fixtures/path-word-author.jsonl`, holds GitHub's real answer for a commit
  whose author was named like a path word ("workflows"), scrubbed: the name is replaced and the path keeps its word
  (G9.5, row R43).
- `uninstall`'s census now counts a runner service that runs as neither this tool's runner user nor you, without
  naming it, as `look` does. Before, it printed such a service's name. It also says the slice and the watch are
  kept for this tool's other runners only when runners of ours are left (G1.12, row R78).
- The `need you` lines for a missing or logged-out GitHub CLI now say, in the line itself, that this skill
  reaches GitHub only through the GitHub CLI and its own login, that no SSH key and no other saved login on the
  computer is used or looked for, and that the step is the person's, in their own terminal (G1.10, row R77).
- `move --verify`, when its deadline passes while GitHub shows our runner offline, now says so and names
  `resume OWNER/NAME` first, then `move OWNER/NAME --verify` again. Before, it said to verify again after the
  next push, which the waiting run does not need (G3.6, row R76).
- `look` now gives the computer's own upkeep ports (remote login, name, address and time services, local name
  discovery) an `ok` line that names what each one is and says it is not counted as something live. Before, a
  remote-login port alone was a `warn`, and an agent asked the person whether to go on at all. Any other port
  open to the network is still a `warn` (G1.7, row R75).
- G11.4, by ruling, with the reason: a runner whose service runs while GitHub has shown it offline for more than
  two watch intervals is named first in `status`, as a `warn` with its way on (`drain --stop`, then `resume`).
  The codon promised a restart; it is made smaller because the watch has no admin rights and cannot restart
  anything, and the runner was seen coming back by itself after a network cut and two suspends in a virtual
  machine. A listener that never reconnects has not been seen; if it is, the row reopens (row R74).
- Tests: a new recorded fixture, `tests/fixtures/runner-life.jsonl`, holds GitHub's real answers for one runner's
  life (registered, idle, busy, held, resumed, removed; tokens removed, scrubbed). The test stand-in answers every
  recorded call exactly as recorded, and the hand-made runner answers carry only what a recorded one carries (G9.3).
- New command `doctor [OWNER/NAME]` (G8.4, INV8): it reads back every promise of the install on this computer as
  it is now (the runner's user, its folder and credential files, the boot service, the limits, the job hooks, the
  disk floor, the runner's version, one copy only, both sides with our labels, the watch), one line each, and
  changes nothing else. The last line counts the promises not kept, each named above with its next step (exit 2).
  A setup or removal cut part-way is undone or finished, read back. Without admin rights or a terminal to ask,
  what only an admin can read is said as not read.
- On a computer with one processor, the limits sentence in `look` and `setup` says "1 of 1" and, plainly, that
  while a job runs it uses all of it, at low priority, and everything else there will be slow (G7.8).
- `status`'s warning for a job waiting on an offline runner names the command that starts it: `resume OWNER/NAME`.
  "1 core" and "1 processor" are singular now.
- Row R17's second half (load and disk kind beside a slow result in `status`) moves to 0.2.0; 0.1.0 keeps
  `look`'s memory and swap reading and `status`'s naming of a job killed by the memory limit.
- `resume` (when it has to start the runner's service) and `drain --stop` now ask for the admin password
  themselves, once, before their admin step. Before, in a terminal where none was asked, `resume` stopped and sent
  the person back to "the terminal where you typed the password" (G2.12, row R73).
- `setup` now asks before it runs jobs on a computer that serves something live, as `look` said it would: it
  names what look found and changes nothing until the person says yes in words (`setup OWNER/NAME
  --beside-live-too`) or chooses another computer. Any port open to the network counts, except the computer's
  own upkeep; a port on 127.0.0.53 (a stock Ubuntu's own name service) is no longer counted as open to the
  network (G1.7, row R72).
- A setup cut part-way (for example when sudo's permission ran out) is found again: `uninstall` takes the
  half-made runner away, and `setup` run again takes it away first, read back, then sets up fresh. A read as
  root that sudo refused is said as not read in the census, never as none (G2.12, row R71).
- When sudo's permission runs out part-way, or the command runs in another terminal, the stop now says to run
  it again from the terminal where the password was typed, and that nothing is done twice (G2.12, row R32).
- On battery a laptop's runner is held by the watch, by default, and the hold lifts on mains power; the laptop
  sentence said this already, and now it is so. `resume OWNER/NAME --on-battery-too` takes jobs on battery,
  `--on-battery-held` goes back (G11.2, row R19).
- `look` names a computer with a lid as a laptop too, not only one with a battery (G11.1).
- Every wait says its deadline once it really waits: `setup`'s wait for the runner online, the start test and
  `resume` now say it too; every `waiting` line names the command to run next (G8.6, G8.7, rows R39, R40).
- The watch reads GitHub's cost rule again once a week; when its words on self-hosted runners change, the next
  `status` says so first, with both versions and dates (G5.10, for row R16).
- Before setup the person hears that a short sleep only delays a job and a sleep of more than about 10 minutes
  fails it on GitHub, from `look`'s numbered block and the skill (G7.9, row R49).
- The recorded GitHub answers used by the tests no longer carry the numbers of the accounts they were recorded
  from (an account's id, node id and avatar link); the scrubber removes them and a test refuses them (G9.4).
- GitHub's API limit: when GitHub refuses for it, the tool names it with GitHub's reset time, makes no call until
  then, and a drain's or `move --verify`'s wait ends with a `waiting` line instead of polling into it; the
  watch's line says it comes back by itself (G8.14, row R68).
- `status` begins with its worst true line: a runner neither idle nor busy is a `warn`, and jobs waiting on a
  runner that is offline or held are a `warn`, first, with what they wait behind and the way on (G5.1, row R67).
- Below 5 GB free for the work folders, the watch holds our runner before the disk fills, and lifts the hold by
  itself once 6 GB are free; until now only `setup` and `resume` checked the floor (G4.3, row R66).
- `look` reads the delay this computer gives a sleep during a job (logind's own setting, no admin rights) and
  the words for the person name it, or say it could not be read, instead of "a little later" (G4.9, row R48).
- `setup` says this version serves one repository per computer, and holds it: a second repository's `setup`
  changes nothing, names the repository already served and says to uninstall it first (G7.6).
- The skill names where to clone: the person's home folder. Seen once, over a restart: nothing that `setup`
  installs ran from a clone under `/tmp`; the watch, the job hooks and the runner came back, and the clone was gone.
- `look` prints the words for the person as one numbered block (`tell the person 1 of 7:` to `7 of 7:`), and the
  skill says to paste it whole, adding the agent's own words only after it (G7.10). Every `stop` and `need you`
  line names what happened and the one next step (G8.12). A reader that stops reading never cuts a command
  short (G8.13). Rows R63 to R65.
- An error answer from GitHub is never taken for "our runner is not listed": `uninstall` deletes nothing here
  until GitHub, read, no longer lists it; `status` and the hold say "could not be read". `status` says a removal
  is owed when an idle runner of a repository no longer private is still listed (G6.1, G5.4). Dates in the plan
  are the day in New York.
- A removed runner's listener can keep running for a while: `setup` again now stops it before registering
  again (without that, the new registration stayed offline); `status` reads GitHub and the service for a
  repository no longer private instead of repeating the watch's record; a hold GitHub took behind an error answer
  is read back (G5.4, G5.12). G5.15 says what the runner fetches before the hook.
- The job-completed hook also deletes the actions a job fetched: GitHub's runner downloads them before any hook
  runs, so even a refused job left them on disk (G4.3).
- Plan 2.0: INV1, INV4 and G5.4 corrected to the guard a real machine has (the job-start hook refuses every
  later job; labels off, and the runner taken off the repository on GitHub's side once idle, with the person's
  own rights; the watch stops no service; G5.12 reads the service the runner stopped itself); G9.7; rows R60
  to R62.
- From two cold starts: `look` prints what the person must hear before setup as `tell the person` lines;
  every open `need you` is exit 3; the gh install line refreshes apt first; `uninstall` says the put-back pull
  request's checks first; every program a service runs is resolved at setup; this computer's guard (the job-start
  hook) refuses a job of a repository GitHub's own event or the watch says is not private, or the watch has not
  read private for 15 minutes; a blind watch is a `stop` line; `status` names a refused job; the skill says a
  person's step is never done another way and the tool's words are quoted exactly (G1.10, G5.15, G6.7, G7.10,
  G8.3, G8.9 to G8.11; rows R52 to R59).
- Plan 1.14, from two cold starts (an agent with a shell on a fresh Ubuntu machine, given one sentence): G1.10
  (the gh install line that works on a fresh image), G8.3 (six line kinds; every open ask is exit 3), G5.15 (a
  blind watch says so and the runner takes no job until it reads the repository private again), G6.7, G7.10, G8.9
  to G8.11; rows R52 to R59.
- Plan 1.13, from G6's run on a stock virtual machine: G7.9 (a long sleep fails the job, said before setup);
  rows for two systemd 255 changes the code now reads (sleep wording, slice load state); rows R49 to R51.
- Plan 1.12: the command that takes everything away is `uninstall` (was `remove`), the family's word; `remove`
  stays free for taking one repository's runner off a computer that serves several. Codon numbers stay.
- G5 Watch and hold, first part (Linux): `status` (both sides of each runner with the time each was read, "idle"
  only when both agree, the queue, the watch's heartbeat), `watch` (a system timer every 5 minutes, run as you),
  the guard for a repository no longer private (held, a 2-minute drain, stopped and kept stopped until you say it
  is private again), `drain --restart` (lifts by itself after the boot), a runner GitHub removed (named, held from a
  restart loop, registered again in place by `setup`), and a warning first for a job waiting behind our hold.
- The skill file, `skills/repo-minions/SKILL.md`: the fixed order, the person's steps, the five line kinds and
  exit codes, what `waiting` means, the sentences said before setup, the cost rule and the safety rules
  (G7.1 to G7.5, G7.7, G7.8, G8.1, G8.2, G8.8).
- Plan 1.11, from G4's run on a stock virtual machine: G6.6 (remove runs as the runner, GitHub first), G5.7 (a job
  that came through a short sleep is not cut), G4.9 (the real sleep delay, 30 s on Ubuntu 24.04); rows R46 to R48.
- G4 Keep ready (Linux): `drain` (hold, wait until no job runs, then optionally `--stop`) and `resume`; `setup
  --limits <processors>,<memory %>`; the memory floor (a memory max under 2 GiB stops setup, with the way out); each
  job's work folder emptied after it; the runner's version read with its self-update left on. **Sleep, in plain
  words:** while a job runs, the runner takes exactly two locks. One blocks only the computer's own idle sleep. The
  other only delays a sleep you ask for, by logind's delay (5 s by default, 30 s on Ubuntu 24.04); it never refuses
  it. Neither holds the lid switch, the power or suspend keys, a low-battery sleep or a shutdown: closing the lid or
  choosing to sleep still puts the computer to sleep, and a job running then is cut.
- Plan 1.10: G4.9, only the idle sleep is held during a job, never the lid switch, a low-battery sleep or a
  sleep the person chose; G4.4 says "falls asleep by itself" (row R45).
- Plan 1.9: G9.6, the gate counts only tests the runner collects and runs to a pass (row R44).
- Plan 1.8, from G3's run on a stock virtual machine: G1.15 (look and move judge jobs alike), G9.5 (scrubbing
  never changes paths); rows R42 and R43.
- Plan 1.7: G5.7 (a cut job is named as cut) moves into 0.1.0 (rows R11 and R29); G4.8 measures the 2 GiB floor
  against the memory max and its stop line names `setup --limits` and what it costs.
- Plan 1.6: five line kinds (`waiting` joins `ok`, `warn`, `stop`, `need you`) and G8.3's whole exit-code table;
  G8.6 to G8.8 (a wait has a deadline, exits 4 and names what next, and is not done); G4.2's interim fixed limits
  said as such; G4.8 (floors), G5.14 (a job killed by our limit is named), G7.8 (the limits said before setup);
  rows R36 to R41.
- Plan 1.5, from G2's run on a stock virtual machine: G1.13 (a virtual disk is not called spinning), G1.14
  (look offers only what this setup does), G2.12 (admin steps stay on the terminal that was asked), G6.5 (stop
  the slice before deleting it), G8.5 (no pager), G5.1 (the OS comes from the minion, not GitHub's list); rows
  R30 to R35.
- Plan 1.4, from a stock virtual machine: G4.6 (a service stop cancels the job, so drain first), G2.9 (the
  unit's Restart=no and missing Wants=), G5.7 (a cut job is marked failure); rows R27 to R29.
- Plan 1.3: G1.12, other people's things on a shared computer are counted, never named (row R26); G9.4,
  recorded fixtures are scrubbed of tokens, email addresses and real names (row R25).
- Plan 1.2: G12.2 carries the idle numbers seen on a real runner (machine kind, runner version, and what twenty
  runners come to).
- Plan 1.1: G4.7, a stop is SIGTERM and read back, never two copies of one runner (seen on a real runner);
  row R24; every promise row has its tracking issue.
- Plan 1.0: the DNA Strand Master Plan (8 invariants, 12 genes, 12 platform contracts to check, 3 milestones,
  10 real-machine proofs) and 23 promise rows from lessons already learned. Nothing is built yet.
