#!/bin/sh
# Repeat the fresh-clone checks: clone the committed repo into a new empty folder (and into fresh Linux containers), run ./setup then ./try, save the output, and compare each ./try with the ./try of this checkout.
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

# The answers from ./try in this checkout. Every fresh clone's ./try must print the same.
echo "reference ./try in $ROOT, python $("$ROOT/.venv/bin/python" -V 2>&1)"
(cd "$ROOT" && ./try) > "$TMP/try-main.txt" 2>&1 || echo "reference ./try failed in $ROOT" >&2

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
            echo "--- python $(.venv/bin/python -V 2>&1)"
            echo "--- ./try"
            ./try > "$TMP/mac-try.txt" 2>&1 || echo "TRY FAILED"
            cat "$TMP/mac-try.txt"
            if cmp -s "$TMP/try-main.txt" "$TMP/mac-try.txt"; then echo "IDENTICAL"
            else echo "FAILED: the answers differ"; diff "$TMP/try-main.txt" "$TMP/mac-try.txt"; fi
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
                docker run --rm --platform "$p" -v "$TMP/src:/src:ro" -v "$TMP/try-main.txt:/ref.txt:ro" "$IMAGE" sh -c '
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
                    echo "--- python $(.venv/bin/python -V 2>&1)"
                    echo "--- ./try"; ./try > /tmp/try.txt 2>&1 || { cat /tmp/try.txt; exit 1; }
                    cat /tmp/try.txt
                    if cmp -s /ref.txt /tmp/try.txt; then echo "IDENTICAL"
                    else echo "FAILED: the answers differ"; diff /ref.txt /tmp/try.txt; fi
                ' || echo "FAILED on $p"
            done
        } 2>&1 | tee "$OUT/fresh-clone-linux.txt"
        ! grep -q FAILED "$OUT/fresh-clone-linux.txt" || FAIL=1
        ;;
    *) echo "unknown check: $what (use mac or linux)" >&2; exit 1 ;;
    esac
done
exit $FAIL
