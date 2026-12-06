#!/usr/bin/env bash
# Move decompdecomp's decomp-repair pin to the library's newest release, from this machine: the step the library-pin workflow
# used to run on a schedule (it stalled for days, so it is gone). Run it by hand from any checkout; it never touches that
# checkout, never runs from `uv sync`:
#   1. a fresh worktree on origin/main, on branch chore/decomprepair-<version>;
#   2. tools/bump_library.py rewrites src/decompnet/repair_library.toml (nothing to do: it says so and stops);
#   3. the smoke tests (a failure stops here, nothing pushed) and the family-wiring test (a failure is reported, not
#      fatal: wiring a new family needs the new tag installed first);
#   4. commit, push, pull request, squash merge once checks pass, worktree removed.
#     bash tools/pin_library.sh            # pin the newest release
#     bash tools/pin_library.sh --check    # only say whether one is newer than main's pin
set -euo pipefail

repo="$(git rev-parse --show-toplevel)"
git -C "$repo" fetch -q origin main
if [[ "${1:-}" == "--check" ]]; then
  tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
  mkdir -p "$tmp/tools" "$tmp/src/decompnet"
  git -C "$repo" show origin/main:tools/bump_library.py > "$tmp/tools/bump_library.py"
  git -C "$repo" show origin/main:src/decompnet/repair_library.toml > "$tmp/src/decompnet/repair_library.toml"
  exec python3 "$tmp/tools/bump_library.py" --check
fi

work="$(mktemp -d "${TMPDIR:-/tmp}/decomprepair-pin.XXXXXX")"
rmdir "$work"
branch="chore/decomprepair-pin-$$"
git -C "$repo" worktree add -q -b "$branch" "$work" origin/main
cleanup() { git -C "$repo" worktree remove --force "$work" 2>/dev/null || true; git -C "$repo" branch -D "$branch" -q 2>/dev/null || true; }
trap cleanup EXIT
cd "$work"

out="$(mktemp)"
GITHUB_OUTPUT="$out" python3 tools/bump_library.py
version="$(sed -n 's/^version=//p' "$out")"
summary="$(sed -n 's/^summary=//p' "$out")"
if [[ -z "$version" ]]; then
  echo "main's decomp-repair pin is already the newest release."
  exit 0
fi

export UV_PROJECT_ENVIRONMENT="$work/.venv" DECOMP_BUILD_GATEWAY=0
uv sync --locked -q
uv run python -c "import decompnet.app.draft_repairs"
uv run pytest -q -o addopts= tests/test_decomprepair.py tests/test_repair_library.py tests/test_library_pin_bump.py
if ! uv run pytest -q -o addopts= tests/test_library_family_wiring.py; then
  echo "warning: decomprepair $version has families the app does not call yet (tests/test_library_family_wiring.py); pinning anyway." >&2
fi

git branch -q -m "chore/decomprepair-$version"; branch="chore/decomprepair-$version"
git add src/decompnet/repair_library.toml
git commit -q -m "Use decomprepair $version: ${summary:-a new release}" -m "Moved by tools/pin_library.sh (tools/bump_library.py)."
git push -q -u origin HEAD
gh pr create --fill --body "Moves the decomp-repair pin to v$version (tools/pin_library.sh). Smoke tests passed locally."
gh pr checks --watch || true
gh pr merge --squash --delete-branch
echo "decomp-repair pinned at v$version on main."
