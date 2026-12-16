#!/usr/bin/env bash
# A scheduled deep pass: pick a project with open functions at random and give it the Deep Permuter until a
# time of day, compiler scratch in RAM. Run it from launchd (tools/launchd/com.decompdecomp.nightly-deep-pass.plist)
# or cron. When the home's app is already running it uses that app (whose scratch is wherever it was started with)
# and leaves it running; otherwise it starts one with tools/decomp-ramdisk.sh serve and quits it at the end, which
# ejects the RAM disk. Its own commands run with --no-sync: the home's app may be running from this checkout's
# environment, and uv must not rebuild it underneath (the launcher's own start syncs it while nothing runs).
set -euo pipefail

if [[ ${1:-} == --help || ${1:-} == -h ]]; then
    echo "Usage: $0 [--until HH:MM] [decomp deep-pass start options]"
    echo "Run the deep pass on a random project until HH:MM (default 09:00), the app headless with compiler scratch in RAM."
    echo "Set DECOMP_HOME to the data home to use (default: this checkout's own, ~/Decomp-RetroReversing-dev)."
    exit 0
fi

until=09:00
if [[ ${1:-} == --until ]]; then
    until=${2:?--until needs HH:MM}
    shift 2
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
command -v uv >/dev/null || { echo "Install uv, or put it on this job's PATH." >&2; exit 1; }
home=${DECOMP_HOME:-$HOME/Decomp-RetroReversing-dev}
echo "$(date '+%F %T') nightly deep pass: home $home, until $until"

# Keep the computer awake while this script runs (macOS); Linux schedulers keep it running anyway.
if command -v caffeinate >/dev/null; then
    caffeinate -i -w $$ &
fi

started=
cleanup() {
    if [[ -n "$started" ]]; then
        uv run --no-sync decomp stop || true
        wait "$started" || true  # the RAM disk launcher ejects its disk once the app has quit
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if uv run --no-sync decomp deep-pass status >/dev/null 2>&1; then
    echo "The app is already running for $home: using it, and leaving it running."
else
    tools/decomp-ramdisk.sh serve &
    started=$!
fi

uv run --no-sync decomp deep-pass start --random --wait 600 --until "$until" "$@"
