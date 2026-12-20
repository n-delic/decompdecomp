#!/usr/bin/env bash
# Launch from this checkout with a temporary compiler workspace in RAM.
set -euo pipefail

if [[ ${1:-} == --help || ${1:-} == -h ]]; then
    echo "Usage: $0 [decomp arguments]"
    echo "Run decompdecomp with compiler scratch on a 1 GiB macOS RAM disk or Linux /dev/shm."
    exit 0
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
command -v uv >/dev/null || { echo "Install uv before running this launcher." >&2; exit 1; }

device=
scratch=
shm=
child=
interrupted=0

cleanup() {
    local status=$?
    if [[ -n "$device" ]] && ! diskutil eject "$device"; then
        echo "Could not eject the compiler RAM disk ($device)." >&2
        if [[ "$status" == 0 ]]; then status=1; fi
    fi
    if [[ -n "$shm" ]] && ! rm -rf -- "$shm"; then
        echo "Could not remove the compiler scratch directory ($shm)." >&2
        if [[ "$status" == 0 ]]; then status=1; fi
    fi
    exit "$status"
}

stop() {
    interrupted=$1
    if [[ -n "$child" ]]; then
        # uv forwards termination to decompdecomp. Let it finish saving before ejecting.
        trap '' INT TERM HUP
        kill -TERM "$child" 2>/dev/null || true
        wait "$child" || true
        exit "$interrupted"
    fi
}

trap cleanup EXIT
trap 'stop 130' INT
trap 'stop 143' TERM
trap 'stop 129' HUP

case "$(uname -s)" in
    Darwin)
        # The attach output names the device created by this invocation.
        if diskutil image attach --help >/dev/null 2>&1; then
            attached=$(diskutil image attach --noMount --plist ram://2097152)
        else
            attached=$(hdiutil attach -nomount -plist ram://2097152)
        fi
        candidate=$(plutil -extract system-entities.0.dev-entry raw - <<< "$attached")
        candidate=${candidate#/dev/}
        [[ "$candidate" =~ ^disk[0-9]+$ ]]
        info=$(diskutil info -plist "$candidate")
        [[ "$(plutil -extract VirtualOrPhysical raw - <<< "$info")" == Virtual &&
           "$(plutil -extract BusProtocol raw - <<< "$info")" == 'Disk Image' &&
           "$(plutil -extract TotalSize raw - <<< "$info")" == 1073741824 ]]
        device=$candidate
        if (( interrupted )); then exit "$interrupted"; fi
        volume="decompdecomp-ram-$$"
        diskutil eraseVolume HFS+ "$volume" "$device"
        info=$(diskutil info -plist "$device")
        mount=$(plutil -extract MountPoint raw - <<< "$info")
        [[ "$mount" == "/Volumes/$volume" && -d "$mount" ]]
        # macOS journals every change on every local volume; compiles would keep fseventsd busy.
        # It reads no_log only when a volume mounts, so mark the volume and remount it.
        mkdir -p -- "$mount/.fseventsd"
        touch -- "$mount/.fseventsd/no_log" "$mount/.metadata_never_index"
        diskutil unmount "$device"
        diskutil mount "$device"
        info=$(diskutil info -plist "$device")
        mount=$(plutil -extract MountPoint raw - <<< "$info")
        [[ "$mount" == "/Volumes/$volume" && -d "$mount" ]]
        scratch="$mount/compiler"
        mkdir -m 700 -- "$scratch"
        ;;
    Linux)
        if [[ "$(stat -f -c %T /dev/shm)" != tmpfs ]]; then
            echo "This launcher needs /dev/shm mounted as tmpfs." >&2
            exit 1
        fi
        shm=$(mktemp -d /dev/shm/decompdecomp-compiler.XXXXXXXX)
        scratch=$shm
        ;;
    *)
        echo "This RAM scratch launcher supports macOS and Linux." >&2
        exit 1
        ;;
esac

if (( interrupted )); then exit "$interrupted"; fi
export DECOMP_COMPILER_TMPDIR="$scratch"
echo "Compiler scratch: $DECOMP_COMPILER_TMPDIR"
uv run decomp "$@" <&0 &
child=$!
if (( interrupted )); then stop "$interrupted"; fi
wait "$child"
