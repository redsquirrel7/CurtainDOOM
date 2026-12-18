#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
root=${1:-"$(dirname "$here")/../chocolate-doom-curtain"}
# Never modify an existing checkout. A rerun is allowed only for our own clone.
mkdir -p -- "$(dirname -- "$root")"
if [[ ! -e "$root" ]]; then
  git clone --depth 1 --branch chocolate-doom-3.1.1 https://github.com/chocolate-doom/chocolate-doom.git "$root"
  touch "$root/.curtaindoom-source"
elif [[ ! -f "$root/.curtaindoom-source" ]]; then
  echo 'Refusing to modify an existing directory not created by this script.' >&2
  exit 1
fi
python3 "$here/patch_engine.py" "$root"
cmake -S "$root" -B "$root/build" -DCMAKE_BUILD_TYPE=Release
cmake --build "$root/build" --target chocolate-doom --parallel 4
printf '\nCurtainDOOM engine: %s\n' "$(realpath "$root/build/src/chocolate-doom")"
