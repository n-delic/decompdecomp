#!/usr/bin/env bash
# Rebuild the checked-in KMC browser modules with romdev's build replay recipe.
set -euo pipefail

site=$(cd "$(dirname "$0")/.." && pwd)
scratch=$(mktemp -d "$site/.kmc-build.XXXXXX")
trap 'find "$scratch" -depth -delete' EXIT
romdev=ef6deb4c36e35a6fb2b8fb582e44d0d21960023b
mkdir "$scratch/romdev"
git -C "$scratch/romdev" init -q
git -C "$scratch/romdev" fetch -q --depth 1 https://github.com/monteslu/romdev.git "$romdev"
git -C "$scratch/romdev" archive "$romdev" packages/romdevtools/scripts | tar -xf - -C "$scratch"

# Use the app's exact GCC source pin and build Emscripten's worker/MEMFS runtime.
python3 - "$scratch/packages/romdevtools/scripts" <<'PY'
from pathlib import Path
import sys

scripts = Path(sys.argv[1])
pins = scripts / 'versions.json'
pins.write_text(pins.read_text().replace(
    '43d1cdb67ed135879869b5266f01efaaada5e35a', 'e6271f14b095d7d8b2638c2b5e07d0d5cd05bc14'))
recipe = scripts / 'build-decomp-gcc.sh'
recipe.write_text(recipe.read_text().replace(
    '-sENVIRONMENT=node -sNODERAWFS=1', '-sENVIRONMENT=worker -sDYNAMIC_EXECUTION=0'
).replace('  sync_glue "$PKG_OUT/$2.mjs"\n', ''))
PY
docker run --rm --user "$(id -u):$(id -g)" --env HOME=/work --env EM_CACHE=/work/em-cache \
    --volume "$scratch:/work" --workdir /work \
    emscripten/emsdk:4.0.18@sha256:bbe90e2b00acbd1a9596087d88305029f383de1eb71c0cdb20f4e19647265450 \
    bash -c 'LC_ALL=C bash packages/romdevtools/scripts/build-decomp-gcc.sh kmc'

out="$site/public/kmc/vendor"
mkdir -p "$out"
for phase in gcc cpp cc1 as; do
    base="$scratch/packages/romdev-toolchain-decomp-gcc/wasm/kmc-2.7.2/$phase"
    install -m 644 "$base.mjs" "$base.wasm" "$out"
done
