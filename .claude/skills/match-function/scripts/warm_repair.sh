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
# A claim older than 24 hours counts as abandoned. Never point two sessions at one CARGO_TARGET_DIR instead: cargo
# locks it, so builds queue, and each build overwrites the last test binary with another session's source.
set -euo pipefail

SLOTS="${DECOMP_REPAIR_SLOTS:-$HOME/.cache/decomp-repair-slots}"
MAX="${DECOMP_REPAIR_SLOT_MAX:-8}"
REMOTE="${DECOMP_REPAIR_REMOTE:-https://github.com/RetroReversing/decomp-repair.git}"

setup() {
  mkdir -p "$SLOTS/.cargo"
  # Release builds under the slots are incremental (release turns it off by default); CARGO_INCREMENTAL=0 overrides.
  printf '[profile.release]\nincremental = true\n' >"$SLOTS/.cargo/config.toml"
  [ -d "$SLOTS/repo.git" ] || git clone -q --bare "$REMOTE" "$SLOTS/repo.git"
  git -C "$SLOTS/repo.git" config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'
}

stale() {  # $1: claim file; true when older than a day
  [ -n "$(find "$1" -mmin +1440 2>/dev/null)" ]
}

claim() {
  local branch="${1:?usage: warm_repair.sh claim <branch>}"
  setup
  local n slot
  for n in $(seq 1 "$MAX"); do
    slot="$SLOTS/$n"
    mkdir -p "$slot"
    if mkdir "$slot/.claim" 2>/dev/null || { stale "$slot/.claim" && touch "$slot/.claim"; }; then
      echo "$branch $(date '+%F %T')" >"$slot/.claim/who"
      git -C "$SLOTS/repo.git" fetch -q origin
      if [ ! -e "$slot/dr/.git" ]; then
        git -C "$SLOTS/repo.git" worktree prune
        git -C "$SLOTS/repo.git" worktree add -q --detach "$slot/dr" origin/main
      fi
      git -C "$slot/dr" reset -q --hard
      git -C "$slot/dr" clean -qfd -e target
      git -C "$slot/dr" checkout -q -B "$branch" origin/main
      echo "$slot/dr"
      return 0
    fi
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
  local slot
  for slot in "$SLOTS"/[0-9]*; do
    [ -d "$slot" ] || continue
    if [ -d "$slot/.claim" ]; then echo "$slot/dr: $(cat "$slot/.claim/who" 2>/dev/null)"; else echo "$slot/dr: free"; fi
  done
}

case "${1:-}" in
  claim) claim "${2:-}" ;;
  release) release "${2:-}" ;;
  list) list ;;
  *) sed -n '2,18p' "$0"; exit 2 ;;
esac
