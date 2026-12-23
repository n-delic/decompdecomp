#!/usr/bin/env bash
# Borrow a decomp-repair worktree whose release build is already warm, instead of compiling the library from nothing.
#
# The library is one std-only crate (no dependencies to cache), so a new worktree meant a full release build of the
# lib and its tests, about 27 CPU-minutes; several sessions doing that at once kept every core busy. Incremental
# compilation recompiles only the modules an edit touched (a one-module edit: 15 CPU-seconds instead of ~400), but
# its cache is tied to the worktree's absolute path: a target/ cloned into another folder rebuilt everything. So the
# worktrees themselves are reused: a pool of slots at fixed paths, each keeping its target/ between sessions.
#
#   warm_repair.sh claim BRANCH   take a free slot, put it on a new BRANCH from the latest origin/main, print its path.
#                                 When as many repairs are being built as the limit allows, wait in the queue, first come
#                                 first served: after $DECOMP_REPAIR_WAIT seconds (90) it prints NO REPAIR SLOT YET and
#                                 exits 75; the same command again keeps the place (kept 15 minutes after the last try)
#   warm_repair.sh limit [N]      how many repairs may be built at once on this machine (default 4), or change it: the
#                                 user's to decide. Matching sessions are not counted and have no limit (slots.py)
#   warm_repair.sh release DIR BRANCH   give the slot back (after its PR is merged); refused unless BRANCH holds it
#   warm_repair.sh git DIR BRANCH ARGS  run `git ARGS` in the slot, refused unless BRANCH still holds it: use it for
#                                       every commit, reset, checkout and push, so a slot taken over is never touched
#   warm_repair.sh check DIR BRANCH     succeed only while BRANCH holds the slot
#   warm_repair.sh prune                drop old build caches in every free or stale slot (`claim` prunes its own slot)
#   warm_repair.sh list                 show the slots and who holds them
#   warm_repair.sh tool                 print the path of an already built `decomprepair` that knows every rule on origin/main:
#                                       a JSON rule is checked and tried with it, so writing one compiles nothing and takes no slot
#   warm_repair.sh abandon DIR          for a person only: free a stale slot that still has work in it, keeping that
#                                       work (unpushed commits, uncommitted files) on a branch stale/<branch>-<time>
#
# Slots live in $DECOMP_REPAIR_SLOTS (default ~/.cache/decomp-repair-slots), at most $DECOMP_REPAIR_SLOT_MAX (8) worktrees;
# $DECOMP_REPAIR_LIMIT, else the number `limit N` saved, else 4 of them may be held at once.
# A claim counts as abandoned (stale, and `claim` takes the slot over) when any of these holds: it is older than 24
# hours; it was made before the machine last booted (every agent that held it died with the restart); its branch's PR
# in $DECOMP_REPAIR_GH_REPO is merged or closed (needs `gh`; skipped silently without it); or the slot's own keeper
# process (.claim/pid) is gone. `claim` starts that keeper itself, detached, and it lives until `release` removes the
# claim. The holder's pid is never taken from the caller: agents registered their claim-renewal process, which exits
# the moment the function matches, and four slots were taken over with their owners' modules still uncommitted in
# them. $DECOMP_REPAIR_HOLDER_PID is ignored for that reason. `check` and `git` start the keeper again when it is
# gone (someone killed it), so a holder that keeps working keeps its claim. `list` says why a claim is stale.
# A stale slot is never taken over while its worktree has uncommitted files or commits not on origin: `claim` says
# which slot it refused and why, and moves on (one slot was taken from a live holder, losing its uncommitted module).
# Only `abandon`, run by a person, frees such a slot, keeping the work on a branch stale/<branch>-<time>.
# Never point two sessions at one CARGO_TARGET_DIR instead: cargo
# locks it, so builds queue, and each build overwrites the last test binary with another session's source.
set -euo pipefail

SLOTS="${DECOMP_REPAIR_SLOTS:-$HOME/.cache/decomp-repair-slots}"
MAX="${DECOMP_REPAIR_SLOT_MAX:-8}"
NO_SLOT=9  # take_slot found none free
WAITER_SECONDS=900  # a place in the queue is kept this long after its last try
REMOTE="${DECOMP_REPAIR_REMOTE:-https://github.com/RetroReversing/decomp-repair.git}"
GH_REPO="${DECOMP_REPAIR_GH_REPO:-RetroReversing/decomp-repair}"

setup() {
  mkdir -p "$SLOTS/.cargo"
  # Release builds under the slots are incremental (release turns it off by default); CARGO_INCREMENTAL=0 overrides.
  # Each build is capped at $DECOMP_REPAIR_BUILD_JOBS jobs (default: a quarter of the cores, at least 2). rustc's
  # codegen threads take their tokens from cargo's jobserver, so the cap holds inside one crate too: uncapped, two
  # slots' `cargo test --release` took ~12 of 18 cores, pushed the load to 40 and froze the app for 23 s at a time.
  # CARGO_BUILD_JOBS overrides it for one command.
  #
  # That cap is per cargo command, so it did not hold across slots: three agents' `cargo test --release` at once ran
  # six rustc processes on ~10 of 18 cores and ~35 GB of memory, and the load reached 60. Every compile in a slot
  # therefore goes through rustc-wrapper.sh (written below), which waits for one of $DECOMP_REPAIR_RUSTC_MAX tokens
  # shared by all slots (default: 2) and runs rustc at `nice` $DECOMP_REPAIR_NICE
  # (default 20), so the app and its judge come first. A build that waits for a token simply takes longer.
  # The tokens are the machine's, in $DECOMP_REPAIR_TOKENS (default ~/.cache/decomp-repair-tokens): the app's own build
  # of the library takes one too (native_library.py). One compile peaks at about 11 GB, so there is at most one per
  # 16 GB of memory, whatever $DECOMP_REPAIR_RUSTC_MAX asks for: four at once ran a 16 GB Mac out of memory.
  #
  # Capping how fast a build runs did not cap how much is built: `cargo test --release` with no target compiles the
  # library's unit tests (35 MB of source at release level) and all fifteen integration tests, and seven agents ran
  # it at once, one for 35 minutes, with the load at 85 on 18 cores. The wrapper therefore refuses a compile whose
  # cargo command is `cargo test` with no target (`--lib`, `--test NAME`, `--bin`, `--doc`, `--example`) and says
  # which targets to run instead; the library's CI runs the whole suite (a pull request's `check` when enabled, `release` after a merge). A person who needs it
  # all in a slot sets DECOMP_REPAIR_FULL_TESTS=1. A command it cannot read (no `ps`) is let through.
  #
  # DECOMP_REPAIR_LOOSE_RULES makes a slot's library read its rules/ when it runs, so adding or editing a rule compiles
  # nothing. Only slots set it: a library that is installed or moved must carry its rules.
  #
  # The wrapper also names each crate's incremental cache after the crate alone. rustc names that cache after cargo's
  # `-C metadata`, a hash that includes the package's version, and every release bumps the version (five releases in
  # nine hours): each slot claimed after a release compiled the library and its tests from nothing again, three
  # slots at once on 7 cores and 20 GB. With a fixed `metadata` per crate (and one for its `--test` build) the cache
  # outlives the bump, and rustc recompiles what changed. This is safe only because the library has no dependencies:
  # two versions of one crate in a build would need different metadata.
  local cores jobs rustcs wrapper fits
  cores="$(getconf _NPROCESSORS_ONLN 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 8)"
  jobs="${DECOMP_REPAIR_BUILD_JOBS:-$(( cores / 4 > 2 ? cores / 4 : 2 ))}"
  rustcs="${DECOMP_REPAIR_RUSTC_MAX:-2}"
  wrapper="$SLOTS/.cargo/rustc-wrapper.sh"
  fits=$(( ($(memory_gb) + 2) / 16 ))   # +2: Linux reports a little less than is fitted
  write_wrapper "$wrapper" "$rustcs" "${DECOMP_REPAIR_NICE:-20}" "$(( fits > 1 ? fits : 1 ))"
  printf '[build]\njobs = %s\nrustc-wrapper = "%s"\n\n[profile.release]\nincremental = true\n\n[env]\nDECOMP_REPAIR_LOOSE_RULES = "1"\n' "$jobs" "$wrapper" \
    >"$SLOTS/.cargo/config.toml"
  [ -d "$SLOTS/repo.git" ] || git clone -q --bare "$REMOTE" "$SLOTS/repo.git"
  git -C "$SLOTS/repo.git" config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'
}

memory_gb() {  # this machine's memory in GB; 16 when it can't be read
  local bytes
  if [ -n "${DECOMP_REPAIR_MEMORY_GB:-}" ]; then echo "$DECOMP_REPAIR_MEMORY_GB"; return; fi
  bytes="$(sysctl -n hw.memsize 2>/dev/null || awk '/^MemTotal/{printf "%.0f", $2 * 1024}' /proc/meminfo 2>/dev/null || true)"
  case "$bytes" in ''|*[!0-9]*) echo 16 ;; *) echo $(( bytes / 1073741824 )) ;; esac
}

write_wrapper() {  # $1: path, $2: default token count, $3: default niceness, $4: the most tokens its memory allows; the rustc wrapper every slot build uses
  local tmp="$1.$$"
  cat >"$tmp" <<EOF
#!/usr/bin/env bash
# Written by warm_repair.sh (setup): cargo runs every rustc of a slot build through this. A compile waits for one of
# \${DECOMP_REPAIR_RUSTC_MAX:-$2} tokens (at most $4 on this machine) shared by all slots and the app, then runs at nice \${DECOMP_REPAIR_NICE:-$3}.
# The cap is soft: a token whose holder died is taken back, and two waiters may both reclaim one.
case " \$* " in *" --crate-name "*) ;; *) exec "\$@" ;; esac   # version and target probes
case " \$* " in *" --crate-name ___ "*) exec "\$@" ;; esac
# The whole test suite is not built in a slot (see warm_repair.sh, setup): only the targets the command names.
if [ -z "\${DECOMP_REPAIR_FULL_TESTS:-}" ]; then
  cargo_line="\$(ps -o command= -p "\$PPID" 2>/dev/null || true)"
  cargo_line=" \${cargo_line%% -- *} "   # what follows \`--\` goes to the test binary, not to cargo
  case "\$cargo_line" in
    *" test "*|*" t "*)
      case "\$cargo_line" in
        *" --lib "*|*" --test "*|*" --test="*|*" --bin "*|*" --bin="*|*" --doc "*|*" --example "*|*" --example="*) ;;
        *)
          echo "warm_repair: the whole test suite is not run in a slot. It compiles the library's unit tests and every" >&2
          echo "integration test at release level (minutes of every core; seven such runs at once held the machine at" >&2
          echo "a load of 85), and the library's CI runs it on your pull request. Run what your change touches:" >&2
          echo "  a JSON rule needs no cargo at all: check it with the binary 'warm_repair.sh tool' prints" >&2
          echo "  cargo test --release --test rule_files        the rule engine (tests/rule_files.rs)" >&2
          echo "  cargo test --release --lib -- <module>        a module's own unit tests" >&2
          echo "  cargo test --release --test golden            an answer the recorded corpus holds" >&2
          echo "CI runs the rest: the pull request's check when that workflow is on, the release run after the merge." >&2
          exit 1 ;;
      esac ;;
  esac
fi
name="" kind=lib prev=""
for a in "\$@"; do
  if [ "\$prev" = "--crate-name" ]; then name="\$a"; fi
  if [ "\$a" = "--test" ]; then kind=test; fi
  prev="\$a"
done
args=()
for a in "\$@"; do   # cargo's version-dependent hash out, the crate's own name in: the incremental cache keeps its folder
  case "\$a" in
    metadata=*) a="metadata=slot-\$name-\$kind" ;;
    -Cmetadata=*) a="-Cmetadata=slot-\$name-\$kind" ;;
  esac
  args+=("\$a")
done
max="\${DECOMP_REPAIR_RUSTC_MAX:-$2}"
[ "\$max" -le $4 ] || max=$4   # one compile takes about 11 GB: more than the memory holds only swap
dir="\${DECOMP_REPAIR_TOKENS:-\$HOME/.cache/decomp-repair-tokens}"
if ! mkdir -p "\$dir" 2>/dev/null || [ ! -w "\$dir" ]; then dir="$SLOTS/.cargo/rustc-tokens"; mkdir -p "\$dir"; fi
got=""
while [ -z "\$got" ]; do
  for i in \$(seq 1 "\$max"); do
    t="\$dir/\$i"
    if mkdir "\$t" 2>/dev/null; then echo \$\$ >"\$t/pid"; got="\$t"; break; fi
    p="\$(cat "\$t/pid" 2>/dev/null || true)"
    if [ -n "\$p" ]; then
      kill -0 "\$p" 2>/dev/null || rm -rf "\$t"
    elif [ -n "\$(find "\$t" -maxdepth 0 -mmin +1 2>/dev/null)" ]; then
      rm -rf "\$t"   # made but never given a pid: its wrapper died in between
    fi
  done
  [ -n "\$got" ] || sleep 1
  if [ -z "\$got" ] && ! kill -0 "\$PPID" 2>/dev/null; then exit 1; fi   # its cargo was stopped: nobody wants this compile
done
nice -n "\${DECOMP_REPAIR_NICE:-$3}" "\${args[@]}" <&0 &
child=\$!
trap 'kill "\$child" 2>/dev/null' TERM INT HUP
status=0
wait "\$child" || status=\$?
while kill -0 "\$child" 2>/dev/null; do status=0; wait "\$child" || status=\$?; done
rm -rf "\$got"
exit "\$status"
EOF
  chmod +x "$tmp"
  mv -f "$tmp" "$1"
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

keep_unpushed() {  # $1: slot worktree; keep unpushed commits and uncommitted files of its branch on stale/<branch>-<time>
  local dr="$1" b n head tree idx dirty="" backup
  [ -e "$dr/.git" ] || return 0
  b="$(git -C "$dr" symbolic-ref -q --short HEAD 2>/dev/null || echo detached)"
  head="$(git -C "$dr" rev-parse -q --verify HEAD 2>/dev/null)" || return 0
  n="$(git -C "$dr" rev-list --count "$head" --not --remotes=origin 2>/dev/null || echo 0)"
  # Uncommitted work (tracked edits and new files, never target/) becomes one commit on top, through a scratch index
  # so the worktree itself is untouched until the reset that follows.
  idx="$(mktemp)"; rm -f "$idx"
  GIT_INDEX_FILE="$idx" git -C "$dr" read-tree "$head"
  GIT_INDEX_FILE="$idx" git -C "$dr" add -A -- . ':(exclude)target' ':(exclude)target/**' 2>/dev/null || true
  tree="$(GIT_INDEX_FILE="$idx" git -C "$dr" write-tree)"
  rm -f "$idx"
  if [ "$tree" != "$(git -C "$dr" rev-parse "$head^{tree}")" ]; then
    head="$(git -C "$dr" -c user.name=warm_repair -c user.email=warm_repair@localhost commit-tree "$tree" -p "$head" \
      -m "uncommitted work of $b, kept when its slot was taken over")"
    dirty=" and its uncommitted files"
  fi
  [ "$n" -gt 0 ] || [ -n "$dirty" ] || return 0
  backup="stale/$b-$(date +%Y%m%d-%H%M%S)"
  git -C "$dr" branch -q "$backup" "$head"
  echo "kept $n unpushed commit(s) of $b$dirty on branch $backup in $dr" >&2
}

work_in() {  # $1: slot worktree; prints what work it holds (uncommitted files, unpushed commits) and succeeds, or fails
  local dr="$1" head n dirty
  [ -e "$dr/.git" ] || return 1
  head="$(git -C "$dr" rev-parse -q --verify HEAD 2>/dev/null)" || return 1
  n="$(git -C "$dr" rev-list --count "$head" --not --remotes=origin 2>/dev/null || echo 0)"
  dirty="$(git -C "$dr" status --porcelain --untracked-files=all -- . ':(exclude)target' ':(exclude)target/**' 2>/dev/null | wc -l | tr -d ' ')"
  [ "$n" -gt 0 ] || [ "$dirty" -gt 0 ] || return 1
  echo "$dirty uncommitted file(s), $n unpushed commit(s) on $(git -C "$dr" symbolic-ref -q --short HEAD 2>/dev/null || echo detached)"
}

start_keeper() {  # $1: claim dir; a detached process that lives until the claim is released; prints its pid
  nohup bash -c 'while [ -d "$1" ]; do sleep 20; done' warm_repair_keeper "$1" </dev/null >/dev/null 2>&1 &
  echo $!
}

slot_of() {  # $1: slot worktree; prints its absolute path, or fails when it is not a slot
  local dr
  dr="$(cd "$1" 2>/dev/null && pwd)" || { echo "$1 does not exist" >&2; return 1; }
  case "$dr" in "$SLOTS"/*/dr) echo "$dr" ;; *) echo "$dr is not a slot under $SLOTS" >&2; return 1 ;; esac
}

check() {  # $1: slot worktree, $2: the caller's branch; fails unless that branch still holds the slot
  local dr branch="${2:?give the branch you claimed the slot for}" claim held
  dr="$(slot_of "${1:?usage: warm_repair.sh check <slot dir> <branch>}")" || return 1
  claim="$(dirname "$dr")/.claim"
  held="$(cut -d' ' -f1 "$claim/who" 2>/dev/null || true)"
  if [ "$held" != "$branch" ]; then
    echo "slot $dr is not held by $branch (held by: ${held:-nobody}); it was released or taken over. Do not commit," \
      "reset or push there: claim a new slot, and look for your work on stale/$branch-* in $dr" >&2
    return 1
  fi
  local pid
  pid="$(cat "$claim/pid" 2>/dev/null || true)"
  if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null; then
    start_keeper "$claim" >"$claim/pid"
    echo "slot $dr: its keeper process was gone (never pkill it); started a new one" >&2
  fi
  if [ "$(git -C "$dr" symbolic-ref -q --short HEAD 2>/dev/null || true)" != "$branch" ]; then
    echo "slot $dr is held by $branch but is not on that branch; check it out with warm_repair.sh git" >&2
  fi
}

prune_target() {  # $1: a slot's worktree; drop build caches no current build uses
  # rustc names each incremental cache folder after a hash of the build's settings (toolchain, flags, features, the
  # crate's own manifest) and cargo does the same for build-script output, so every such change starts a new folder
  # and nothing removes the old ones: one slot reached 137 GB in a week (54 copies of decomprepair_core's 2.2 GB
  # cache), all slots 1.2 TB. Keep the two newest incremental folders per crate name: the library and its `--test`
  # build are both `decomprepair_core-*`, and keeping one deleted the other's 2 GB cache at every claim, so each
  # session compiled the library or its tests from nothing. Of cargo's own output keep the newest folder per unit.
  local t="$1/target" d f k
  [ -d "$t" ] || return 0
  for d in "$t"/*/incremental; do
    [ -d "$d" ] || continue
    ls -t "$d" | awk '{ c = $0; sub(/-[^-]*$/, "", c); if (seen[c]++ >= 2) print }' | while read -r f; do rm -rf "${d:?}/$f"; done
  done
  for d in "$t"/*/build/*; do
    [ -d "$d" ] || continue
    if ls -d "$d"/*/fingerprint >/dev/null 2>&1; then
      # cargo 1.9x and later: build/<package>/<hash>/ holds one unit each (the library, a binary, a test, the build
      # script), named by its fingerprint file. Keeping "the newest four" here deleted the library and the binaries
      # whenever four tests were newer; a unit's older hashes (other versions and flags) are what piles up.
      ls -t "$d" | while read -r f; do
        k="$(ls "$d/$f/fingerprint" 2>/dev/null | grep '\.json$' | head -1 || true)"
        [ -z "$k" ] || echo "$k $f"
      done | awk 'seen[$1]++ { print $2 }' | while read -r f; do rm -rf "${d:?}/$f"; done
    else  # older cargo: build/<package>-<hash>/ is a build script's output
      ls -t "$d" | tail -n +5 | while read -r f; do rm -rf "${d:?}/$f"; done
    fi
  done
}

limit() {  # how many repairs may be built at once
  local saved
  saved="${DECOMP_REPAIR_LIMIT:-$(cat "$SLOTS/limit" 2>/dev/null || true)}"
  case "$saved" in ''|*[!0-9]*|0) echo 4 ;; *) echo "$saved" ;; esac
}

now() { perl -MTime::HiRes=time -e 'printf "%.6f", time' 2>/dev/null || date +%s; }

waiting() {  # "since branch" of everyone in the queue, first come first; a place nobody tried for lately is dropped
  local ticket
  for ticket in "$SLOTS"/waiting/*; do
    [ -f "$ticket" ] || continue
    if [ -n "$(find "$ticket" -mmin +$(( WAITER_SECONDS / 60 )) 2>/dev/null)" ]; then rm -f "$ticket"; continue; fi
    cat "$ticket" 2>/dev/null || true
  done | sort -n
}

held() {  # the branches whose claim is live: a stale claim builds nothing, whatever work it still holds
  local claim
  for claim in "$SLOTS"/[0-9]*/.claim; do
    [ -d "$claim" ] || continue
    stale_reason "$claim" >/dev/null || cut -d' ' -f1 "$claim/who" 2>/dev/null || true
  done
}

claim() {
  local branch="${1:?usage: warm_repair.sh claim <branch>}" ticket ahead busy cap deadline said="" code
  setup
  mkdir -p "$SLOTS/waiting"
  ticket="$SLOTS/waiting/$(printf %s "$branch" | tr -c 'A-Za-z0-9._-' _)"
  [ -f "$ticket" ] || echo "$(now) $branch" >"$ticket"
  deadline=$(( $(date +%s) + ${DECOMP_REPAIR_WAIT:-90} ))
  while :; do
    touch "$ticket"
    # the queue is read before the claims: whoever leaves it in between is then counted twice, never missed
    ahead="$(waiting | awk -v b="$branch" '$2 == b { exit } { n++ } END { print n + 0 }')"
    busy="$(held)"
    cap="$(limit)"
    if [ $(( $(printf '%s' "$busy" | grep -c . || true) + ahead )) -lt "$cap" ]; then
      # in a subshell of its own, not as an `if` condition: bash ignores `set -e` inside a condition, and a failed git
      # step would then hand out a slot that isn't on the branch
      set +e
      (set -e; take_slot "$branch")
      code=$?
      set -e
      if [ "$code" != "$NO_SLOT" ]; then
        rm -f "$ticket"
        exit "$code"
      fi
    fi
    if [ -z "$said" ]; then
      echo "waiting for a repair slot: $(printf '%s' "$busy" | grep -c . || true) of $cap repairs being built" \
        "($(echo $busy)), $ahead ahead of you" >&2
      said=1
    fi
    if [ "$(date +%s)" -ge "$deadline" ]; then
      echo "NO REPAIR SLOT YET: run the same command again to keep waiting (your place is kept for" \
        "$(( WAITER_SECONDS / 60 )) minutes). Don't build in a worktree of your own instead: the limit is there to keep" \
        "the machine usable. warm_repair.sh list shows who builds." >&2
      exit 75
    fi
    sleep "${DECOMP_REPAIR_POLL:-15}"
  done
}

take_slot() {  # $1: branch; the first slot nobody holds, or exits with NO_SLOT
  local branch="$1" n slot reclaim work
  for n in $(seq 1 "$MAX"); do
    slot="$SLOTS/$n"
    mkdir -p "$slot"
    reclaim=""
    if mkdir "$slot/.claim" 2>/dev/null; then :
    elif reclaim="$(stale_reason "$slot/.claim")"; then
      if work="$(work_in "$slot/dr")"; then
        echo "refused slot $n: its claim ($(cat "$slot/.claim/who" 2>/dev/null)) is stale ($reclaim) but $slot/dr" \
          "still has work in it: $work. Not taking it over; its holder must push or release it, or a person runs" \
          "warm_repair.sh abandon $slot/dr" >&2
        continue
      fi
      echo "taking over slot $n: its claim ($(cat "$slot/.claim/who" 2>/dev/null)) is stale: $reclaim" >&2
      kill "$(cat "$slot/.claim/pid" 2>/dev/null)" 2>/dev/null || true
      rm -f "$slot/.claim/pid"
    else
      continue
    fi
    echo "$branch $(date '+%F %T')" >"$slot/.claim/who"
    date +%s >"$slot/.claim/epoch"
    start_keeper "$slot/.claim" >"$slot/.claim/pid"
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
    prune_target "$slot/dr"
    echo "$slot/dr"
    return 0
  done
  exit "$NO_SLOT"
}

release() {
  local dr pid
  check "${1:-}" "${2:-}" || exit 1
  dr="$(slot_of "$1")"
  git -C "$dr" checkout -q --detach
  pid="$(cat "$(dirname "$dr")/.claim/pid" 2>/dev/null || true)"
  rm -rf "$(dirname "$dr")/.claim"
  [ -z "$pid" ] || kill "$pid" 2>/dev/null || true
  echo "released $dr"
}

abandon() {  # $1: slot worktree; a person's decision to free a stale slot, keeping its work on a stale/ branch
  local dr claim reason
  dr="$(slot_of "${1:?usage: warm_repair.sh abandon <slot dir>}")" || exit 1
  claim="$(dirname "$dr")/.claim"
  if [ -d "$claim" ] && ! reason="$(stale_reason "$claim")"; then
    echo "refused: slot $dr is held by a live claim ($(cat "$claim/who" 2>/dev/null)); it can only be released" >&2
    exit 1
  fi
  keep_unpushed "$dr"
  git -C "$dr" reset -q --hard
  git -C "$dr" clean -qfd -e target
  git -C "$dr" checkout -q --detach origin/main
  kill "$(cat "$claim/pid" 2>/dev/null)" 2>/dev/null || true
  rm -rf "$claim"
  echo "abandoned $dr${reason:+ (stale: $reason)}"
}

slot_git() {  # $1: slot worktree, $2: the caller's branch, rest: git arguments
  local dr="${1:-}" branch="${2:-}"
  check "$dr" "$branch" || exit 1
  shift 2
  exec git -C "$(slot_of "$dr")" "$@"
}

list() {
  local slot reason work
  for slot in "$SLOTS"/[0-9]*; do
    [ -d "$slot" ] || continue
    if [ -d "$slot/.claim" ]; then
      reason="$(stale_reason "$slot/.claim" || true)"
      work="$(work_in "$slot/dr" || true)"
      echo "$slot/dr: $(cat "$slot/.claim/who" 2>/dev/null)${reason:+ [stale: $reason]}${work:+ [work: $work]}"
    else
      echo "$slot/dr: free"
    fi
  done
  echo "limit: $(limit) repairs built at once (warm_repair.sh limit N changes it)"
  waiting | awk '{ print "waiting " NR ": " $2 }'
}

tool() {  # the built `decomprepair` of any slot that accepts the most rules of origin/main; only reads the slots
  local rules bin refused best="" fewest=""
  [ -d "$SLOTS/repo.git" ] || { echo "no slots yet: nothing is built here" >&2; exit 1; }
  git -C "$SLOTS/repo.git" fetch -q origin || true
  rules="$(mktemp -d)"
  trap "rm -rf '$rules'" EXIT  # expanded now: the variable is gone when the script exits
  # Through a file, never `git archive | tar`: bsdtar stops at the end-of-archive marker while git is still writing the
  # padding after it, so git died of SIGPIPE and `pipefail` ended `tool` with status 141 and not a word.
  git -C "$SLOTS/repo.git" archive -o "$rules/rules.tar" origin/main rules
  tar -x -f "$rules/rules.tar" -C "$rules"
  while IFS= read -r bin; do
    [ -x "$bin" ] || continue
    if "$bin" rules check "$rules"/rules/*.json >/dev/null 2>&1; then echo "$bin"; return; fi
    # One rule written for an engine nobody has built yet must not leave every matcher without a checker (they build
    # nothing), so keep the build that refuses the fewest, the newest of equals, and say which rules it can't read.
    refused="$(for f in "$rules"/rules/*.json; do "$bin" rules check "$f" >/dev/null 2>&1 || basename "$f"; done)"
    # refusing everything is a broken or ancient build, not one that is a little behind
    [ "$(wc -l <<<"$refused")" -lt "$(ls "$rules"/rules/*.json | wc -l)" ] || continue
    if [ -z "$fewest" ] || [ "$(wc -l <<<"$refused")" -lt "$(wc -l <<<"$fewest")" ]; then best="$bin"; fewest="$refused"; fi
  done < <(ls -t "$SLOTS"/[0-9]*/dr/target/release/decomprepair 2>/dev/null)
  if [ -n "$best" ]; then
    echo "note: this build is older than some rules on origin/main and refuses" $fewest"." \
      "It checks every other rule; a rule that uses the same new keys needs a newer build (a builder's next one)." >&2
    echo "$best"
    return
  fi
  echo "no built decomprepair here can check rules. A builder makes one, in a slot:" \
    "cargo build --release --bin decomprepair" >&2
  exit 1
}

case "${1:-}" in
  claim) claim "${2:-}" ;;
  prune) for n in $(seq 1 "$MAX"); do  # free slots only: a held slot may be building
           if [ ! -d "$SLOTS/$n/.claim" ] || stale_reason "$SLOTS/$n/.claim" >/dev/null; then prune_target "$SLOTS/$n/dr"; fi
         done ;;
  release) release "${2:-}" "${3:-}" ;;
  check) check "${2:-}" "${3:-}" ;;
  git) shift; slot_git "$@" ;;
  list) list ;;
  limit) case "${2:-}" in
           '') limit ;;
           *[!0-9]*|0) echo "limit takes a number of repairs, 1 or more" >&2; exit 2 ;;
           *) mkdir -p "$SLOTS"; echo "$2" >"$SLOTS/limit"; limit ;;
         esac ;;
  tool) tool ;;
  abandon) abandon "${2:-}" ;;
  *) sed -n '2,42p' "$0"; exit 2 ;;
esac
