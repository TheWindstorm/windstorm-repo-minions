# Known faults in 0.1.7

What we know to be wrong in this version and what to do about it. The few that can cost you something also stand on
the release page and in the README's part "Known limits".

- Known: on Linux, after a power cut in the middle of a job, the next job may end one other program of the runner's
  own account. It never reaches yours. Due 0.2.0.
- Known, due 0.2.0 (row R373, issue #622): what `status` says on updates of this skill does not read what a company
  sends Claude Code over the network. Type `/plugin` in Claude Code and open the Marketplaces tab: it shows which one
  holds.
- Known, due 0.2.0: where Claude Code's updates are switched off by an environment variable or by a company's
  settings, setup still names `--updates-on`. It cannot help there; setup then says why and changes nothing.
- A known fault, in every version since 0.1.0 (row R374, issue #623, due 0.2.0): if `look` or `setup` says that GitHub
  could not be asked, with "API rate limit exceeded" or "HTTP 429" in the line, wait up to an hour and run it again;
  nothing on your computer needs a change.
- A known fault, in every version since 0.1.0 (row R377, issue #626, due 0.2.0): where a line of this tool says "HTTP
  0", it read no answer from GitHub, which never gives that number. The cause can be GitHub's side, or your own
  network or proxy: check those and https://www.githubstatus.com, then run the same command again. The words around
  it, such as that GitHub refused a change or did not remove the runner, were not read from GitHub then.
- A known fault, in every version since 0.1.0 (row R378, issue #627, due 0.2.0): if GitHub gives no answer at the one
  moment `setup` asks it for a registration token, `setup` stops half-way and says what it left on your computer. Run
  the same `setup` command again: it goes on from there.
