#!/usr/bin/env bash
# A scheduled Autopilot over every project (tools/autopilot_all.py), compiler scratch in RAM. Run it from launchd
# (tools/launchd/com.decompdecomp.daily-autopilot.plist) or cron. Like tools/decomp-nightly-deep-pass.sh: when the
# home's app is already running it uses that app and leaves it running; otherwise it starts one with
# tools/decomp-ramdisk.sh serve and quits it at the end, which ejects the RAM disk. A run that finds the last one still
# going exits (autopilot_all.py's lock on its progress file). Its own commands run with --no-sync: the home's app may
# be running from this checkout's environment, and uv must not rebuild it underneath.
set -euo pipefail

if [[ ${1:-} == --help || ${1:-} == -h ]]; then
    echo "Usage: $0 [autopilot_all.py options, e.g. --parallel 10]"
    echo "Run Autopilot over every project, starting the app headless with compiler scratch in RAM if it isn't running."
    echo "Set DECOMP_HOME to the data home to use (default: this checkout's own, ~/Decomp-RetroReversing-dev)."
    exit 0
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
command -v uv >/dev/null || { echo "Install uv, or put it on this job's PATH." >&2; exit 1; }
home=${DECOMP_HOME:-$HOME/Decomp-RetroReversing-dev}
export DECOMP_HOME=$home
echo "$(date '+%F %T') daily Autopilot: home $home"

# Keep the computer awake while this script runs (macOS).
if command -v caffeinate >/dev/null; then
    caffeinate -i -w $$ &
fi

started=
cleanup() {
    if [[ -n "$started" ]]; then
        echo "$(date '+%F %T') quitting the app this run started"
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
    echo "The app isn't running for $home: starting it headless, compiler scratch in RAM."
    tools/decomp-ramdisk.sh serve </dev/null &
    started=$!
fi

# (It waits for the app it started to answer.)
uv run --no-sync python -u tools/autopilot_all.py --home "$home" "$@"
