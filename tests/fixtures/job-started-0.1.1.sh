#!/bin/bash
# Windstorm Repo Minions, job started (G4.4, G4.9, G5.7, G5.15). Written by setup; owned by root.
# It refuses the job unless the watch read this repository private in the last 15 minutes. Then it holds
# the computer's own idle sleep off and delays (never refuses) a sleep you ask for, while this job runs.
export PATH='/usr/bin:/bin'
FOLDER='/home/minions-runner/runners/example-org-example-repo'
STATE="$FOLDER/_minions"
SEEN='/var/lib/windstorm-repo-minions/seen/example-org-example-repo'
mkdir -p "$STATE" && chmod 700 "$STATE"
REC='/var/lib/windstorm-repo-minions/example-org-example-repo/jobs.log'
oom="$(awk '/^oom_kill /{print $2}' '/sys/fs/cgroup/minions.slice/memory.events' 2>/dev/null)"
[ -w "$(dirname "$REC")" ] && printf 'start %s %s %s %s %s\n' "$(date -u +%s)" "${GITHUB_RUN_ID:-?}" "${GITHUB_RUN_ATTEMPT:-?}" "${oom:-?}" "${GITHUB_JOB:-?}" >> "$REC"
seen_ok() {
  v="$(cat "$SEEN" 2>/dev/null)"
  case "$v" in ''|*[!0-9]*) return 1 ;; esac
  now="$(date +%s)"
  [ "$v" -le $(( now + 60 )) ] && [ $(( now - v )) -le 900 ]  # a time in the future is not fresh
}
# GitHub's own record of the event that started this job names the repository and whether it is private (push,
# pull_request and workflow_dispatch seen; a schedule's record has no repository). When the record cannot be read or
# names no repository, the watch's record alone decides: that is neither a refusal nor a pass by itself.
event="$(python3 -I -c 'import json,os
try: r = json.load(open(os.environ["GITHUB_EVENT_PATH"])).get("repository") or dict()
except Exception: r = dict()
print("public" if r.get("private") is False or r.get("visibility") == "public" else "private" if r.get("private") is True else "none")' 2>/dev/null)"
if [ "$event" = public ]; then
REC='/var/lib/windstorm-repo-minions/example-org-example-repo/jobs.log'
oom="$(awk '/^oom_kill /{print $2}' '/sys/fs/cgroup/minions.slice/memory.events' 2>/dev/null)"
[ -w "$(dirname "$REC")" ] && printf 'refused-public %s %s %s %s %s\n' "$(date -u +%s)" "${GITHUB_RUN_ID:-?}" "${GITHUB_RUN_ATTEMPT:-?}" "${oom:-?}" "${GITHUB_JOB:-?}" >> "$REC"
  echo "::error::Windstorm Repo Minions refused this job before any of its steps: GitHub's own record of this event says the repository is not private, and this computer takes no job of a repository that is not private. On that computer, status says what to do."
  exit 1
fi
if [ "$(cat "$SEEN" 2>/dev/null)" != public ] && ! seen_ok; then
  echo "minions: the watch has not read this repository private in the last 15 minutes; waiting up to 6 minutes for it to"
  for _ in $(seq 36); do sleep 10; seen_ok && break; [ "$(cat "$SEEN" 2>/dev/null)" = public ] && break; done
fi
if [ "$(cat "$SEEN" 2>/dev/null)" = public ]; then
REC='/var/lib/windstorm-repo-minions/example-org-example-repo/jobs.log'
oom="$(awk '/^oom_kill /{print $2}' '/sys/fs/cgroup/minions.slice/memory.events' 2>/dev/null)"
[ -w "$(dirname "$REC")" ] && printf 'refused-public %s %s %s %s %s\n' "$(date -u +%s)" "${GITHUB_RUN_ID:-?}" "${GITHUB_RUN_ATTEMPT:-?}" "${oom:-?}" "${GITHUB_JOB:-?}" >> "$REC"
  echo "::error::Windstorm Repo Minions refused this job before any of its steps: the repository is no longer private, and this computer takes no job of a repository that is not private. On that computer, status says what to do."
  exit 1
fi
if ! seen_ok; then
REC='/var/lib/windstorm-repo-minions/example-org-example-repo/jobs.log'
oom="$(awk '/^oom_kill /{print $2}' '/sys/fs/cgroup/minions.slice/memory.events' 2>/dev/null)"
[ -w "$(dirname "$REC")" ] && printf 'refused-stale %s %s %s %s %s\n' "$(date -u +%s)" "${GITHUB_RUN_ID:-?}" "${GITHUB_RUN_ATTEMPT:-?}" "${oom:-?}" "${GITHUB_JOB:-?}" >> "$REC"
  echo "::error::Windstorm Repo Minions refused this job before any of its steps: the watch on that computer has not read the repository private in the last 15 minutes, so it may not be private now. On that computer, status says why and what to do."
  exit 1
fi
# R89: a hold left by an earlier job whose end hook never ran (its service stopped mid-job) ends here first.
if [ -f "$STATE/inhibit.pid" ]; then
  old="$(cat "$STATE/inhibit.pid")"
  case "$old" in ''|*[!0-9]*) ;; *) kill -TERM -- "-$old" 2>/dev/null || kill -TERM "$old" 2>/dev/null ;; esac
  rm -f "$STATE/inhibit.pid"
fi
if command -v systemd-inhibit >/dev/null 2>&1; then
  env -u RUNNER_TRACKING_ID setsid 'systemd-inhibit' '--what=idle' '--mode=block' '--who=Windstorm Repo Minions' '--why=a job is running; this holds only the computer'\''s own idle sleep' 'systemd-inhibit' '--what=sleep' '--mode=delay' '--who=Windstorm Repo Minions' '--why=a job is running; a sleep you ask for still happens, a few seconds later' 'sleep' '21600' </dev/null >/dev/null 2>&1 &
  pid="$!"
  echo "$pid" > "$STATE/inhibit.pid"
  # Each systemd-inhibit takes its lock before it starts what it runs: once the last one's sleep runs, both
  # locks are held. Wait for that (5 s at most), so the job's first step already runs under them.
  for _ in $(seq 50); do pgrep -g "$pid" -x sleep >/dev/null 2>&1 && break; sleep 0.1; done
  if pgrep -g "$pid" -x sleep >/dev/null 2>&1; then
    echo "minions: this computer will not fall asleep by itself during this job (a sleep you ask for still happens)"
  else
    echo "minions: the locks against sleep were not seen taken; this computer may fall asleep by itself during this job"
  fi
else
  echo "minions: systemd-inhibit is missing, so this computer may fall asleep by itself during this job"
fi
exit 0
