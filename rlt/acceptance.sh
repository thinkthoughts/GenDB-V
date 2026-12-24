#!/usr/bin/env bash
# RLT-GDB-001A: independent acceptance runner (Linux x86_64). No AI model, API credential or paid synthesis.
#
# usage: rlt/acceptance.sh [--install] [--full] [--home DIR] [--out DIR]
#   (default)   core tier: repository, toolchain, correspondence, the published proof, mutations, evidence controls
#   --install   download the pinned Verus, Z3 and Rust into the home; both archives are checked against RLT digests
#   --full      also build gendb and run import, serve, admission controls and the SQLSpec probes
#   --home DIR  toolchain home (default $GENDB_VERUS_HOME, else ~/rlt-gendb-toolchains)
#   --out DIR   new result directory (default ~/rlt-gdb-001a-<UTC time>)
#
# Needs: git, python3 (3.9+), a C compiler, about 4 GB of disk for the toolchain. --install: curl, unzip, rustup.
# --full: cargo 1.88+, Python 3.12 with venv, about 6 GB more; PostgreSQL server binaries give the second oracle.
# Time on 2 cores: core about 35 minutes; --full adds about 30 minutes and a first gendb build of up to 45 minutes.
# Exit: 0 every registered expectation met, 1 a FAIL or TIMEOUT, 2 usage or setup error, 3 something was BLOCKED.
set -euo pipefail
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
home=${GENDB_VERUS_HOME:-$HOME/rlt-gendb-toolchains} out= install= full=
while [ $# -gt 0 ]; do
  case $1 in
    --install) install=1 ;;
    --full) full=1 ;;
    --home) home=${2:?--home needs a directory}; shift ;;
    --out) out=${2:?--out needs a directory}; shift ;;
    *) sed -n '2,16p' "$0" >&2; exit 2 ;;
  esac
  shift
done
out=${out:-$HOME/rlt-gdb-001a-$(date -u +%Y%m%dT%H%M%SZ)}
[ ! -e "$out" ] || { echo "acceptance.sh: $out exists" >&2; exit 2; }
[ "$(uname -sm)" = "Linux x86_64" ] || { echo "acceptance.sh: BLOCKED, the pinned toolchain is Linux x86_64" >&2; exit 3; }
base=ef60392f24a3cca2edad7b03b6617152b66b0dfe
git -C "$repo" cat-file -e "$base^{commit}" 2>/dev/null || {
  echo "acceptance.sh: baseline $base is absent (shallow clone?); run: git fetch origin main" >&2; exit 2; }
mkdir -p "$home"; home=$(cd "$home" && pwd)
pins=$repo/rlt/lib/toolchain-digests.json
digest() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["downloads"][sys.argv[2]])' "$pins" "$1"; }

if [ -n "$install" ]; then
  verus_zip=verus-0.2026.09.13.671956e-x86-linux.zip
  z3_whl=z3_solver-4.16.0.0-py3-none-manylinux_2_27_x86_64.whl
  mkdir -p "$home/downloads" "$home/verus/0.2026.09.13.671956e" "$home/z3/4.16.0-manylinux_2_27"
  fetch() { # NAME URL
    [ -f "$home/downloads/$1" ] || curl -fSL -o "$home/downloads/$1" "$2"
    echo "$(digest "$1")  $home/downloads/$1" | sha256sum -c -
  }
  fetch "$verus_zip" "https://github.com/verus-lang/verus/releases/download/release/0.2026.09.13.671956e/$verus_zip"
  fetch "$z3_whl" "https://github.com/Z3Prover/z3/releases/download/z3-4.16.0/$z3_whl"
  unzip -q -o "$home/downloads/$verus_zip" -d "$home/verus/0.2026.09.13.671956e"
  unzip -q -o "$home/downloads/$z3_whl" -d "$home/z3/4.16.0-manylinux_2_27"
  chmod +x "$home/z3/4.16.0-manylinux_2_27/z3_solver-4.16.0.0.data/data/bin/z3"
  RUSTUP_HOME=$home/rustup CARGO_HOME=$home/cargo rustup toolchain install 1.98.1 --profile minimal \
    --component rustfmt,rustc-dev,llvm-tools --no-self-update
fi

args=(--home "$home" --out "$out")
if [ -n "$full" ]; then
  py312=$(command -v python3.12) || { echo "acceptance.sh: --full needs python3.12" >&2; exit 2; }
  [ -x "$home/rlt-venv/bin/python3" ] || "$py312" -m venv "$home/rlt-venv"
  "$home/rlt-venv/bin/pip" -q install sqlglot==27.0.0 pyarrow==27.0.0 duckdb==1.5.6
  # The build output stays outside the repository; gendb finds its SQL parser through the path compiled into it.
  (cd "$repo/src/gendb" && CARGO_TARGET_DIR="$home/rlt-target" cargo build --release --locked -p gendb)
  args+=(--gendb "$home/rlt-target/release/gendb" --python "$home/rlt-venv/bin/python3")
fi
exec python3 "$repo/rlt/lib/rlt_gdb.py" "${args[@]}"
