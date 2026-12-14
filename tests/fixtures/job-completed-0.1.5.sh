#!/bin/bash
# Windstorm Repo Minions, job completed (G4.3, G4.4, G5.7). Written by setup; owned by root.
export PATH='/usr/bin:/bin'
FOLDER='/home/minions-runner/runners/example-org-example-repo'
STATE="$FOLDER/_minions"
mkdir -p "$STATE" && chmod 700 "$STATE"
REC='/var/lib/windstorm-repo-minions/example-org-example-repo/jobs.log'
oom="$(awk '/^oom_kill /{print $2}' '/sys/fs/cgroup/minions.slice/memory.events' 2>/dev/null)"
[ -w "$(dirname "$REC")" ] && printf 'end %s %s %s %s %s\n' "$(date -u +%s)" "${GITHUB_RUN_ID:-?}" "${GITHUB_RUN_ATTEMPT:-?}" "${oom:-?}" "${GITHUB_JOB:-?}" >> "$REC"
if [ -f "$STATE/inhibit.pid" ]; then
  pid="$(cat "$STATE/inhibit.pid")"
  case "$pid" in ''|*[!0-9]*) ;; *) kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null ;; esac
  rm -f "$STATE/inhibit.pid"
fi
ws="$(realpath -e -- "${GITHUB_WORKSPACE:-/nonexistent}" 2>/dev/null)"
case "$ws" in
  "$FOLDER/_work/"?*) find "$ws" -mindepth 1 -delete 2>/dev/null; echo "minions: this job's work folder was emptied" ;;
esac
[ -d "$FOLDER/_work/_temp" ] && find "$FOLDER/_work/_temp" -mindepth 1 -delete 2>/dev/null
# The actions a job fetched: downloaded before any hook runs, even for a job the start hook refuses (seen).
acts="$FOLDER/_work/_actions"
if [ -d "$acts" ] && [ -n "$(find "$acts" -mindepth 1 -print -quit 2>/dev/null)" ]; then
  find "$acts" -mindepth 1 -delete 2>/dev/null; echo "minions: the actions this job fetched were deleted"
fi
avail="$(df --output=avail -B1 "$FOLDER" 2>/dev/null | tail -n 1 | tr -d ' ')"
case "$avail" in
  ''|*[!0-9]*) ;;
  *) if [ "$avail" -lt 5368709120 ]; then date -u +%Y-%m-%dT%H:%M:%SZ > "$STATE/disk-low"
       echo "minions: less than 5 GB free for the work folders: run drain before the disk fills"
     else rm -f "$STATE/disk-low"; fi ;;
esac
exit 0
