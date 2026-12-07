#!/usr/bin/env bash
# Borrow a decomp-repair worktree whose release build is already warm, instead of compiling the library from nothing.
#
# The library is one std-only crate (no dependencies to cache), so a new worktree meant a full release build of the
# lib and its tests, about 27 CPU-minutes; several sessions doing that at once kept every core busy. Incremental
# compilation recompiles only the modules an edit touched (a one-module edit: 15 CPU-seconds instead of ~400), but
# its cache is tied to the worktree's absolute path: a target/ cloned into another folder rebuilt everything. So the
# worktrees themselves are reused: a pool of slots at fixed paths, each keeping its target/ between sessions.
#
#   warm_repair.sh claim BRANCH   take a free slot, put it on a new BRANCH from the latest origin/main, print its path
#   warm_repair.sh release DIR    give the slot back (after its PR is merged; uncommitted work there is discarded)
#   warm_repair.sh list           show the slots and who holds them
#
# Slots live in $DECOMP_REPAIR_SLOTS (default ~/.cache/decomp-repair-slots), at most $DECOMP_REPAIR_SLOT_MAX (8).
# A claim counts as abandoned (stale, and `claim` takes the slot over) when any of these holds: it is older than 24
# hours; it was made before the machine last booted (every agent that held it died with the restart); its branch's PR
# in $DECOMP_REPAIR_GH_REPO is merged or closed (needs `gh`; skipped silently without it); or the pid in
# .claim/pid, recorded from $DECOMP_REPAIR_HOLDER_PID when the claimer sets it to its own long-lived process, is gone.
# (Not the claiming shell's pid: an agent's shell exits after every command.) `list` says why a claim is stale. Before
# a stale slot is reused, commits on its branch that origin lacks are kept on a branch stale/<branch>-<time>.
# Never point two sessions at one CARGO_TARGET_DIR instead: cargo
# locks it, so builds queue, and each build overwrites the last test binary with another session's source.
set -euo pipefail

SLOTS="${DECOMP_REPAIR_SLOTS:-$HOME/.cache/decomp-repair-slots}"
MAX="${DECOMP_REPAIR_SLOT_MAX:-8}"
REMOTE="${DECOMP_REPAIR_REMOTE:-https://github.com/RetroReversing/decomp-repair.git}"
GH_REPO="${DECOMP_REPAIR_GH_REPO:-RetroReversing/decomp-repair}"

setup() {
  mkdir -p "$SLOTS/.cargo"
  # Release builds under the slots are incremental (release turns it off by default); CARGO_INCREMENTAL=0 overrides.
  printf '[profile.release]\nincremental = true\n' >"$SLOTS/.cargo/config.toml"
  [ -d "$SLOTS/repo.git" ] || git clone -q --bare "$REMOTE" "$SLOTS/repo.git"
  git -C "$SLOTS/repo.git" config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'
}

boot_epoch() {  # seconds since the epoch at the last boot; empty when unknown
  if [ -n "${DECOMP_REPAIR_BOOT_EPOCH:-}" ]; then echo "$DECOMP_REPAIR_BOOT_EPOCH"; return; fi
  local t=""
  if [ -r /proc/stat ]; then t="$(awk '/^btime/{print $2}' /proc/stat 2>/dev/null || true)"; fi
  if [ -z "$t" ]; then t="$(sysctl -n kern.boottime 2>/dev/null | sed -n 's/.*sec = \([0-9]*\).*/\1/p' || true)"; fi
  if [ -z "$t" ]; then t="$(date -d "$(uptime -s 2>/dev/null)" +%s 2>/dev/null || true)"; fi
  echo "$t"
}

claim_epoch() {  # $1: claim dir; when it was made
  if [ -s "$1/epoch" ]; then cat "$1/epoch"; return; fi
  stat -f %m "$1/who" 2>/dev/null || stat -c %Y "$1/who" 2>/dev/null || stat -f %m "$1" 2>/dev/null || stat -c %Y "$1" 2>/dev/null || echo 0
}

stale_reason() {  # $1: claim dir; prints why the claim is abandoned and succeeds, or fails while it still holds
  local dir="$1" made boot pid branch closed
  made="$(claim_epoch "$dir")"
  if [ "$(( $(date +%s) - made ))" -gt 86400 ]; then echo "older than a day"; return 0; fi
  boot="$(boot_epoch)"
  if [ -n "$boot" ] && [ "$made" -lt "$boot" ]; then echo "made before the last boot"; return 0; fi
  if [ -s "$dir/pid" ]; then
    pid="$(cat "$dir/pid")"
    if ! kill -0 "$pid" 2>/dev/null; then echo "holder pid $pid is gone"; return 0; fi
  fi
  branch="$(cut -d' ' -f1 "$dir/who" 2>/dev/null || true)"
  if [ -n "$branch" ] && [ -z "${DECOMP_REPAIR_NO_GH:-}" ] && command -v gh >/dev/null 2>&1; then
    # Only a PR closed after the claim counts: a reused branch name must not inherit an older PR's end.
    closed="$(gh pr list --repo "$GH_REPO" --head "$branch" --state all --limit 1 \
      --json state,closedAt --jq '.[0] | select(.state != "OPEN") | .closedAt | fromdateiso8601' 2>/dev/null || true)"
    if [ -n "$closed" ] && [ "$closed" -ge "$made" ] 2>/dev/null; then
      echo "PR of $branch is merged or closed"; return 0
    fi
  fi
  return 1
}

keep_unpushed() {  # $1: slot worktree; keep commits of its branch that origin lacks on stale/<branch>-<time>
  local dr="$1" b n backup
  [ -e "$dr/.git" ] || return 0
  b="$(git -C "$dr" symbolic-ref -q --short HEAD 2>/dev/null || true)"
  [ -n "$b" ] || return 0
  n="$(git -C "$dr" rev-list --count "$b" --not --remotes=origin 2>/dev/null || echo 0)"
  [ "$n" -gt 0 ] || return 0
  backup="stale/$b-$(date +%Y%m%d-%H%M%S)"
  git -C "$dr" branch -q "$backup" "$b"
  echo "kept $n unpushed commit(s) of $b on branch $backup in $dr" >&2
}

claim() {
  local branch="${1:?usage: warm_repair.sh claim <branch>}"
  setup
  local n slot reclaim
  for n in $(seq 1 "$MAX"); do
    slot="$SLOTS/$n"
    mkdir -p "$slot"
    reclaim=""
    if mkdir "$slot/.claim" 2>/dev/null; then :
    elif reclaim="$(stale_reason "$slot/.claim")"; then
      echo "taking over slot $n: its claim ($(cat "$slot/.claim/who" 2>/dev/null)) is stale: $reclaim" >&2
      rm -f "$slot/.claim/pid"
    else
      continue
    fi
    echo "$branch $(date '+%F %T')" >"$slot/.claim/who"
    date +%s >"$slot/.claim/epoch"
    [ -z "${DECOMP_REPAIR_HOLDER_PID:-}" ] || echo "$DECOMP_REPAIR_HOLDER_PID" >"$slot/.claim/pid"
    git -C "$SLOTS/repo.git" fetch -q origin
    if [ ! -e "$slot/dr/.git" ]; then
      git -C "$SLOTS/repo.git" worktree prune
      git -C "$SLOTS/repo.git" worktree add -q --detach "$slot/dr" origin/main
    elif [ -n "$reclaim" ]; then
      keep_unpushed "$slot/dr"
    fi
    git -C "$slot/dr" reset -q --hard
    git -C "$slot/dr" clean -qfd -e target
    git -C "$slot/dr" checkout -q -B "$branch" origin/main
    echo "$slot/dr"
    return 0
  done
  echo "all $MAX slots are held (warm_repair.sh list); wait for one, or use a cold worktree" >&2
  exit 1
}

release() {
  local dr="${1:?usage: warm_repair.sh release <slot dir>}"
  dr="$(cd "$dr" && pwd)"
  case "$dr" in "$SLOTS"/*/dr) ;; *) echo "$dr is not a slot under $SLOTS" >&2; exit 1 ;; esac
  git -C "$dr" checkout -q --detach
  rm -rf "$(dirname "$dr")/.claim"
  echo "released $dr"
}

list() {
  local slot reason
  for slot in "$SLOTS"/[0-9]*; do
    [ -d "$slot" ] || continue
    if [ -d "$slot/.claim" ]; then
      reason="$(stale_reason "$slot/.claim" || true)"
      echo "$slot/dr: $(cat "$slot/.claim/who" 2>/dev/null)${reason:+ [stale: $reason]}"
    else
      echo "$slot/dr: free"
    fi
  done
}

case "${1:-}" in
  claim) claim "${2:-}" ;;
  release) release "${2:-}" ;;
  list) list ;;
  *) sed -n '2,24p' "$0"; exit 2 ;;
esac
