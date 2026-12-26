#!/usr/bin/env bash
# Download STIR test data for CI:  bash scripts/ci_fetch_stir_data.sh DEST FILE...
# FILE is a path in UCL/STIR at $STIR_DATA_TAG. A file already in DEST (from the CI cache) is kept. Every download is retried whatever made it fail: curl's own
# --retry does not cover curl itself crashing, which has failed a Windows job.
set -euo pipefail
dest=${1:?usage: ci_fetch_stir_data.sh DEST FILE...}
shift
[ $# -gt 0 ] || { echo "usage: ci_fetch_stir_data.sh DEST FILE..." >&2; exit 2; }
base=${STIR_DATA_URL:-https://raw.githubusercontent.com/UCL/STIR}/${STIR_DATA_TAG:?set STIR_DATA_TAG}
mkdir -p "$dest"
for f in "$@"; do
  out="$dest/$(basename "$f")"
  if [ -s "$out" ]; then continue; fi
  for try in 1 2 3 4 5; do
    if curl -fsSL --max-time 120 -o "$out.part" "$base/$f"; then
      mv "$out.part" "$out"
      break
    fi
    rm -f "$out.part"
    if [ "$try" = 5 ]; then echo "::error::could not download $base/$f"; exit 1; fi
    echo "download of $f failed (try $try), again in $((try * ${RETRY_WAIT:-5})) s"
    sleep $((try * ${RETRY_WAIT:-5}))
  done
done
ls -l "$dest"
