#!/usr/bin/env bash
# resolve-lucid.sh — turn a LucidLink link into a real POSIX path (macOS, LucidLink 3).
#
# CR moved every Mac to LucidLink 3 in Nov 2026; LucidLink 2 is deprecated. Links:
#   LucidLink 3  https://app.lucidlink.com/l/1/<ids>/<token>   (what Airtable carries now)
#   LucidLink 2  lucid://mvo.crunchyroll/file/<hi:lo>/<Name>    (older requests)
# Neither carries a path. Both carry an object id "hi:lo", and on the LucidLink 3
# mount that id IS the inode: (hi << 32) | lo. scripts/lucid_link.py decodes it.
#
#   * A LucidLink 3 link is handed to LucidLink (lucidlink://direct-link?linkPath=…),
#     which reveals the item in Finder (a folder opens; a file is only selected, never
#     opened). We read Finder's selection/front window and accept it only if its inode
#     matches the link, so a stale selection can never be returned.
#   * An old lucid:// link can't be opened any more, so it is found by walking the
#     filespace for the inode (breadth-first, symlinks not followed). A whole-filespace
#     walk is slow (mvo: ~27 s to depth 5), so pass --near with the show folder when
#     you know it. The walk is also the rescue when Finder doesn't answer.
#
# Requirements: macOS, LucidLink 3 running with the filespace mounted under
# /Volumes/crunchyroll (LUCID_MOUNT_BASE overrides), python3.
#
# Usage:   scripts/resolve-lucid.sh [--keep-window] [--near DIR] [--budget SECONDS] URL
# Output:  the resolved /Volumes/... path on stdout (exit 0), or an error (exit 1;
#          exit 2 for a bad link or usage).
#
# The Finder window the reveal opens is closed again once the path is read (only
# windows that did not exist before the call). --keep-window leaves it open.
# Leftovers from older runs: scripts/close-lucid-finder-windows.sh

set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
keep_window=0
near=""
budget=60
while [[ $# -gt 0 ]]; do
  case "$1" in
    --keep-window) keep_window=1; shift ;;
    --near) near="${2:-}"; shift 2 ;;
    --budget) budget="${2:-}"; shift 2 ;;
    -*) echo "error: unknown option $1" >&2; exit 2 ;;
    *) break ;;
  esac
done

url="${1:-}"
if [[ -z "$url" ]]; then
  echo "usage: $0 [--keep-window] [--near DIR] [--budget SECONDS] 'https://app.lucidlink.com/l/1/…' | 'lucid://…'" >&2
  exit 2
fi

fields="$(python3 "$here/lucid_link.py" parse "$url")" || exit 2
IFS=$'\t' read -r kind mount inode open_url name <<<"$fields"

if [[ ! -d "$mount" ]]; then
  echo "error: $mount isn't mounted (is LucidLink 3 running, with that filespace connected?)" >&2
  exit 1
fi

inode_of() { stat -f %i "$1" 2>/dev/null || true; }

# Walk for the inode: --near first (if given), then the whole filespace.
walk() {
  local roots=()
  [[ -n "$near" ]] && roots+=("$near")
  roots+=("$mount")
  echo "resolve-lucid: walking ${roots[*]} for inode $inode (up to ${budget}s)…" >&2
  python3 "$here/lucid_link.py" walk "$inode" "${roots[@]}" --budget "$budget"
}

if [[ "$kind" == "ll2" ]]; then
  if path="$(walk)"; then
    printf '%s\n' "$path"
    exit 0
  fi
  echo "error: old LucidLink 2 link ($name), and nothing with its inode turned up within ${budget}s." >&2
  echo "       Pass --near <show folder> (or a bigger --budget), or ask for the link re-copied from LucidLink 3." >&2
  exit 1
fi

# --- LucidLink 3: reveal in Finder, then check the inode of what Finder shows ---

# Snapshot the Finder windows that already exist, so we only ever close the one(s)
# this reveal opens -- never a window Morgan had open himself.
before="$(osascript -e 'tell application "Finder" to get id of every Finder window' 2>/dev/null || true)"

if ! open "$open_url" 2>/dev/null; then
  echo "error: macOS couldn't open the lucidlink:// link (is LucidLink 3 installed?)" >&2
fi

# Finder's current selection and front-window folder, one POSIX path per line.
read -r -d '' script <<'OSA' || true
tell application "Finder"
  set out to ""
  try
    set sel to selection
    if (count of sel) > 0 then set out to out & POSIX path of (item 1 of sel as alias) & linefeed
  end try
  try
    if (count of Finder windows) > 0 then set out to out & POSIX path of (target of Finder window 1 as alias) & linefeed
  end try
  return out
end tell
OSA

path=""
for _ in $(seq 1 20); do
  while IFS= read -r candidate; do
    [[ -z "$candidate" ]] && continue
    [[ "$candidate" != / ]] && candidate="${candidate%/}"
    if [[ "$(inode_of "$candidate")" == "$inode" ]]; then
      path="$candidate"
      break
    fi
  done <<<"$(osascript -e "$script" 2>/dev/null || true)"
  [[ -n "$path" ]] && break
  /bin/sleep 0.5
done

# Close the Finder window(s) the reveal opened (ids not in the pre-open snapshot).
# Runs on failure too, so a miss doesn't leave a window behind either.
close_new_windows() {
  [[ "$keep_window" == 1 ]] && return 0
  osascript - "$before" >/dev/null 2>&1 <<'OSA' || true
on run argv
  set beforeIds to item 1 of argv
  tell application "Finder"
    -- index backwards: `every Finder window` also enumerates tabs/hidden browsers
    repeat with i from (count of Finder windows) to 1 by -1
      set w to Finder window i
      set wid to (id of w) as text
      if (", " & beforeIds & ", ") does not contain (", " & wid & ", ") then close w
    end repeat
  end tell
end run
OSA
}

close_new_windows

if [[ -z "$path" ]]; then
  echo "resolve-lucid: Finder didn't show the linked item within 10s; falling back to a walk." >&2
  if path="$(walk)"; then
    printf '%s\n' "$path"
    exit 0
  fi
  echo "error: couldn't resolve the link (not synced, no access, or LucidLink not running?). Try --near <show folder>." >&2
  exit 1
fi

printf '%s\n' "$path"
