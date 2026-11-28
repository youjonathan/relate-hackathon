#!/bin/sh
# Repeat the fresh-clone checks: clone the committed repo into a new empty folder (and into fresh Linux containers), run ./setup then ./try, save the output.
#   checks/fresh_clone.sh [mac] [linux]      (no argument: both)
# Mac writes checks/output/fresh-clone-mac.txt. Linux needs a running Docker engine, writes checks/output/fresh-clone-linux.txt, runs linux/amd64 and, on an arm64 machine, linux/arm64.
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT/checks/output"
IMAGE=${IMAGE:-python:3.12-slim}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/relate-fresh-clone-XXXXXX")
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$OUT"
[ $# -gt 0 ] || set -- mac linux
FAIL=0

for what in "$@"; do
    case "$what" in
    mac)
        {
            echo "fresh clone on $(uname -s) $(uname -m), $(date '+%Y-%m-%d %H:%M')"
            echo "commit $(git -C "$ROOT" rev-parse --short HEAD)"
            git clone -q "$ROOT" "$TMP/mac" || exit 1
            cd "$TMP/mac" || exit 1
            echo "--- ./setup"
            ./setup || echo "SETUP FAILED"
            echo "--- second ./setup"
            ./setup || echo "SETUP FAILED"
            echo "--- ./try"
            ./try || echo "TRY FAILED"
        } 2>&1 | tee "$OUT/fresh-clone-mac.txt"
        cd "$ROOT" || exit 1
        ! grep -q FAILED "$OUT/fresh-clone-mac.txt" || FAIL=1
        ;;
    linux)
        docker info >/dev/null 2>&1 || { echo "Docker is not running; start it and run again." >&2; exit 1; }
        git clone -q "$ROOT" "$TMP/src" || exit 1
        case "$(uname -m)" in arm64 | aarch64) PLATFORMS="linux/amd64 linux/arm64" ;; *) PLATFORMS="linux/amd64" ;; esac
        {
            echo "fresh clone in $IMAGE containers, $(date '+%Y-%m-%d %H:%M')"
            echo "commit $(git -C "$ROOT" rev-parse --short HEAD)"
            for p in $PLATFORMS; do
                echo "=== $p"
                docker pull -q --platform "$p" "$IMAGE" >/dev/null
                docker run --rm --platform "$p" -v "$TMP/src:/src:ro" "$IMAGE" sh -c '
                    set -e
                    export DEBIAN_FRONTEND=noninteractive
                    apt-get update -qq >/dev/null 2>&1
                    apt-get install -y -qq --no-install-recommends git curl ca-certificates >/dev/null 2>&1
                    git config --global --add safe.directory "*"
                    git clone -q /src /work
                    cd /work
                    uname -sm; python3 -V
                    echo "--- ./setup"; ./setup
                    echo "--- second ./setup"; ./setup
                    echo "--- ./try"; ./try
                ' || echo "FAILED on $p"
            done
        } 2>&1 | tee "$OUT/fresh-clone-linux.txt"
        ! grep -q FAILED "$OUT/fresh-clone-linux.txt" || FAIL=1
        ;;
    *) echo "unknown check: $what (use mac or linux)" >&2; exit 1 ;;
    esac
done
exit $FAIL
