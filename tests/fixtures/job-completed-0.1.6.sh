#!/bin/bash
# Windstorm Repo Minions, job completed (G4.3, G4.4, G5.7). Written by setup; owned by root.
export PATH='/usr/bin:/bin'
FOLDER='/home/minions-runner/runners/example-org-example-repo'
STATE="$FOLDER/_minions"
own_folder() {
  if ! mkdir -p -- "$STATE" 2>/dev/null; then echo "minions: could not make this hook's own folder ($STATE). What it keeps there is not written"
  elif ! chmod 700 -- "$STATE" 2>/dev/null; then echo "minions: could not close this hook's own folder ($STATE) to other users. It may be readable by others"; fi
}
own_folder
REC='/var/lib/windstorm-repo-minions/example-org-example-repo/jobs.log'
oom="$(awk '/^oom_kill /{print $2}' '/sys/fs/cgroup/minions.slice/memory.events' 2>/dev/null)" || oom=
if [ -w "$(dirname "$REC")" ]; then { printf 'end %s %s %s %s %s\n' "$(date -u +%s)" "${GITHUB_RUN_ID:-?}" "${GITHUB_RUN_ATTEMPT:-?}" "${oom:-?}" "${GITHUB_JOB:-?}" >> "$REC"; } 2>/dev/null || echo "minions: could not write this job's line in the record ($REC)"; fi
if [ -f "$STATE/inhibit.pid" ]; then
  if pid="$(cat "$STATE/inhibit.pid" 2>/dev/null)"; then
    case "$pid" in ''|*[!0-9]*) ;; *) kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || : ;; esac
    rm -f -- "$STATE/inhibit.pid" 2>/dev/null || echo "minions: the file of this job's hold could not be deleted ($STATE/inhibit.pid). It stays"
  elif [ -e "$STATE/inhibit.pid" ]; then
    echo "minions: the hold against sleep could not be read ($STATE/inhibit.pid); it was not ended; a hold ends by itself at the latest 6 hours after the job that made it began"
  fi
fi
# R306: what this job left is deleted, and said to be gone only after it was read gone. All of it as the runner's own user.
# the folder $1 by its own path, only when it is inside this runner's _work and is no link itself
real() {
  case "${1##*/}" in ""|.|..) return 1 ;; esac
  [ -d "$1" ] && [ ! -L "$1" ] && top="$(cd -P -- "$FOLDER" 2>/dev/null && pwd -P)" && up="$(cd -P -- "${1%/*}" 2>/dev/null && pwd -P)" || return 1
  case "$up/${1##*/}" in "$top/_work/"?*) printf '%s\n' "$up/${1##*/}" ;; *) return 1 ;; esac
}
# the first mount in or at $1: another disk, or a folder from elsewhere, which is nothing of this job's. Three answers: 0 and
# its name; 1 = none, and the table was read to its end; 2 = the table could not be read, is empty or is cut, which is never
# "none". A Mac has no such table: there each of these folders is said NOT emptied, and stays.
mounted() {
  table="$(cat -- "$MOUNTS" 2>/dev/null && echo end)" && [ "$table" != end ] || return 2
  while read -r id _ _ _ at _; do
    [ "$id$at" != end ] || return 1
    [ -n "$at" ] || return 2
    case "$at" in *\\*) at="$(printf '%b' "${at//\\/\\0}")" ;; esac
    case "$at" in "$1"|"$1"/*) printf '%s\n' "$at"; return 0 ;; esac
  done <<< "$table"
  return 2
}
# reads $1. 0 = it is empty. Otherwise left says how many are there, counted to 1000 and no further
gone() {
  left="$(LC_ALL=C; export LC_ALL; find "$1" -xdev -mindepth 1 -print0 2>/dev/null | tr -dc '\000' | head -c 1000 | wc -c; [ "${PIPESTATUS[0]}" = 0 ] || echo unread)"
  case "$left" in *unread) read_whole=no; left="${left%unread}" ;; *) read_whole=yes ;; esac
  left=$((left)); [ "$left" = 0 ] && [ "$read_whole" = yes ]
}
# deletes what is in $1, never through a link, never on another disk. Folders this user closed to itself are opened, its
# own only: all that can be reached at once, then one by one on the way down.
empty() {
  find "$1" -xdev -mindepth 1 -delete 2>/dev/null; gone "$1" && return
  find "$1" -xdev -type d -user "$UID" ! -perm -u=rwx -exec chmod u+rwx {} + 2>/dev/null
  find "$1" -xdev -mindepth 1 -delete 2>/dev/null; gone "$1" && return
  find "$1" -xdev -type d -user "$UID" ! -perm -u=rwx -exec chmod u+rwx {} ';' 2>/dev/null
  find "$1" -xdev -mindepth 1 -delete 2>/dev/null
}
# $1 what it is, $2 its folder, $3 the words when it is empty
say_gone() {
  if gone "$2"; then [ -z "$3" ] || echo "minions: $3"; return; fi
  if [ "$left" = 0 ]; then n="what is still there after this job could not be read"
  else n="at least $left files and folders are still there after this job"; fi
  echo "minions: NOT emptied: $1, $2: $n. The runner's own user did not get all of it deleted, or something of this job still writes there; the next job can meet what is left. On that computer, delete it as its owner or as an administrator"
}
MOUNTS=/proc/self/mountinfo
ws= ; temp= ; acts=
for what in ws temp acts; do
  case "$what" in
    ws) given="${GITHUB_WORKSPACE:-}"; given="${given%/}"; name="this job's work folder" ;;
    temp) given="$FOLDER/_work/_temp"; name="this job's temporary folder" ;;
    acts) given="$FOLDER/_work/_actions"; name="the folder of the actions this job fetched" ;;
  esac
  [ -d "$given" ] || continue
  if ! dir="$(real "$given")"; then
    echo "minions: NOT emptied: $name, $given: it is a link, or not inside this runner's own work folder, so nothing in it was touched"; continue
  fi
  on="$(mounted "$dir")" && rc=0 || rc=$?
  case $rc in
    0) echo "minions: NOT emptied: $name, $dir: another disk or folder is mounted there ($on), so nothing in it was touched"; continue ;;
    1) ;;
    *) echo "minions: NOT emptied: $name, $dir: whether a disk or a folder is mounted there could not be read, so nothing in it was touched"; continue ;;
  esac
  # the actions are downloaded before any hook runs, even for a job the start hook refuses (seen)
  [ "$what" = acts ] && gone "$dir" && continue
  empty "$dir" || :  # what stays is read and said below
  case "$what" in ws) ws="$dir" ;; temp) temp="$dir" ;; acts) acts="$dir" ;; esac
done
# read once more a moment later, so that a program of this job that still writes there is met
[ -z "$ws$temp$acts" ] || sleep 1
[ -z "$ws" ] || say_gone "this job's work folder" "$ws" "this job's work folder was emptied"
[ -z "$temp" ] || say_gone "this job's temporary folder" "$temp" ""
[ -z "$acts" ] || say_gone "the folder of the actions this job fetched" "$acts" "the actions this job fetched were deleted"
avail="$(df --output=avail -B1 "$FOLDER" 2>/dev/null | tail -n 1 | tr -d ' ')" || avail=
case "$avail" in
  ''|*[!0-9]*) ;;
  *) if [ "$avail" -lt 5368709120 ]; then date -u +%Y-%m-%dT%H:%M:%SZ > "$STATE/disk-low" || :
       echo "minions: less than 5 GB free for the work folders: run drain before the disk fills"
     else rm -f "$STATE/disk-low" || :; fi ;;
esac
exit 0
