#!/usr/bin/env bash
# RLT-GDB-001C: independent acceptance (Linux x86_64). No AI model or credential.
#
# usage: rlt/001c/acceptance.sh [--home DIR] [--out DIR] [--only ID,ID]
#   --home DIR   toolchain home made by `rlt/acceptance.sh --install --full` (default ~/rlt-gendb-toolchains): Verus, gendb, Python 3.12
#   --out DIR    new result directory (default ~/rlt-gdb-001c-<UTC time>)
#   --only IDS   a subset of the probes
# Builds PostgreSQL REL_18_7 from the pinned commit in the home when it is absent (needs git, make, gcc, bison, flex, perl,
# ICU and zlib headers). As root, the server runs as the user postgres, which must exist and be able to read the home.
# Expected: 90 PASS and one FAIL (T08, a recorded registration error), exit 1. About 32 minutes on 2 cores after the builds.
set -euo pipefail
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
home=$HOME/rlt-gendb-toolchains out=$HOME/rlt-gdb-001c-$(date -u +%Y%m%dT%H%M%SZ) only=()
while [ $# -gt 0 ]; do
  case $1 in
    --home) home=${2:?}; shift ;;
    --out) out=${2:?}; shift ;;
    --only) only=(--only "${2:?}"); shift ;;
    *) sed -n '2,12p' "$0" >&2; exit 2 ;;
  esac
  shift
done
home=$(cd "$home" && pwd)
commit=f5c41f6681c910b3f69951bf6fb97c6d74605d25 pg=$home/postgresql-18.7
[ -x "$home/rlt-target/release/gendb" ] || { echo "acceptance.sh: run rlt/acceptance.sh --install --full --home $home first" >&2; exit 2; }
if [ ! -x "$pg/bin/postgres" ]; then
  git clone -q --depth 1 --branch REL_18_7 https://github.com/postgres/postgres "$home/postgresql-src"
  [ "$(git -C "$home/postgresql-src" rev-parse HEAD)" = "$commit" ] || { echo "acceptance.sh: REL_18_7 is not $commit" >&2; exit 2; }
  (cd "$home/postgresql-src" && ./configure --prefix="$pg" --with-icu --without-readline >/dev/null && make -s -j"$(nproc)" >/dev/null && make -s install >/dev/null)
fi
exec python3 -B "$repo/rlt/001c/run.py" --home "$home" --gendb "$home/rlt-target/release/gendb" --python "$home/rlt-venv/bin/python3" \
  --pg "$pg/bin" --out "$out" ${only[@]+"${only[@]}"}
