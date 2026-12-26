#!/usr/bin/env bash
# Download STIR test data for CI:  bash scripts/ci_fetch_stir_data.sh DEST FILE...
# FILE is a path in UCL/STIR at $STIR_DATA_TAG. A file already in DEST (from the CI cache) is kept.
# raw.githubusercontent.com sometimes answers 503 to one runner for minutes while the others get their files,
# so waiting alone does not help: each try also asks git, which uses another GitHub server. Every failure is
# retried whatever caused it: curl's own --retry does not cover curl itself crashing, which has failed a Windows job.
set -euo pipefail
dest=${1:?usage: ci_fetch_stir_data.sh DEST FILE...}
shift
[ $# -gt 0 ] || { echo "usage: ci_fetch_stir_data.sh DEST FILE..." >&2; exit 2; }
tag=${STIR_DATA_TAG:?set STIR_DATA_TAG}
base=${STIR_DATA_URL:-https://raw.githubusercontent.com/UCL/STIR}/$tag
repo=${STIR_GIT_URL:-https://github.com/UCL/STIR}
wait=${RETRY_WAIT:-10}
mkdir -p "$dest"
clone=$(mktemp -d)
trap 'rm -rf "$clone"' EXIT

# from_git FILE: print FILE at the tag, downloading only that file and not the history
from_git() {
  git init -q "$clone" &&
    git -C "$clone" -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=60 \
      fetch -q --depth 1 --filter=blob:none "$repo" "refs/tags/$tag" &&
    git -C "$clone" cat-file blob "FETCH_HEAD:$1"
}

for f in "$@"; do
  out="$dest/$(basename "$f")"
  if [ -s "$out" ]; then continue; fi
  for try in 1 2 3 4 5; do
    if curl -fsSL --max-time 120 -o "$out.part" "$base/$f" || from_git "$f" > "$out.part"; then
      mv "$out.part" "$out"
      break
    fi
    rm -f "$out.part"
    if [ "$try" = 5 ]; then echo "::error::could not download $f from $base or $repo"; exit 1; fi
    echo "download of $f failed (try $try), again in $((try * wait)) s"
    sleep $((try * wait))
  done
done
ls -l "$dest"
