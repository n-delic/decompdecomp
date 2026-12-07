#!/usr/bin/env bash
# Delete remote branches whose pull requests were merged (or closed) in the
# decompdecomp fork and decomp-repair. Squash merges leave branches that
# `git branch --merged` can't see, so we ask GitHub which PR heads are done.
#
# Usage: tools/prune_merged_branches.sh [--yes] [--days N] [--include-closed] [repo ...]
#   Dry run by default; --yes deletes. --days N (default 7) keeps branches whose PR
#   finished in the last N days. Branches with an open PR, protected branches and
#   the default branch are never touched.
set -euo pipefail

YES=0; DAYS=7; STATES=merged; REPOS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --yes) YES=1 ;;
    --days) DAYS="$2"; shift ;;
    --include-closed) STATES=closed ;;   # "closed" in gh = merged + closed unmerged
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) REPOS+=("$1") ;;
  esac
  shift
done
[ ${#REPOS[@]} -eq 0 ] && REPOS=(RetroReversing/decompdecomp RetroReversing/decomp-repair)

cutoff=$(python3 -c "import datetime as d;print((d.datetime.now(d.timezone.utc)-d.timedelta(days=$DAYS)).strftime('%Y-%m-%dT%H:%M:%SZ'))")

for repo in "${REPOS[@]}"; do
  echo "== $repo"
  default=$(gh repo view "$repo" --json defaultBranchRef -q .defaultBranchRef.name)
  existing=$(gh api --paginate "repos/$repo/branches?per_page=100" -q '.[] | select(.protected|not) | .name' | sort -u)
  open=$(gh pr list -R "$repo" --state open --limit 1000 --json headRefName -q '.[].headRefName' | sort -u)
  done_heads=$(gh pr list -R "$repo" --state "$STATES" --limit 5000 \
      --json headRefName,headRepositoryOwner,closedAt,mergedAt \
      -q ".[] | select(.headRepositoryOwner.login == \"${repo%%/*}\")
             | select((.mergedAt // .closedAt) < \"$cutoff\") | .headRefName" | sort -u)
  candidates=$(comm -12 <(echo "$existing") <(echo "$done_heads") | comm -23 - <(echo "$open") | grep -vx "$default" || true)
  if [ -z "$candidates" ]; then echo "  nothing to delete"; continue; fi
  n=0
  while read -r b; do
    n=$((n+1))
    if [ $YES -eq 1 ]; then
      enc=$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1],safe=""))' "$b")
      gh api -X DELETE "repos/$repo/git/refs/heads/$enc" >/dev/null && echo "  deleted $b" || echo "  FAILED  $b"
    else
      echo "  would delete $b"
    fi
  done <<< "$candidates"
  echo "  $n branch(es)$([ $YES -eq 1 ] || echo ' (dry run; pass --yes to delete)')"
done
