#!/usr/bin/env bash
# The whole two-copy story in a temp folder. Run from the repo root: bash demo/two-copies.sh
# KEEP=1 keeps the temp folder.
set -euo pipefail
export PYTHONPATH=src DO_NOT_TRACK=1
PY=.venv/bin/python
WORK="$(mktemp -d "${TMPDIR:-/tmp}/two-copies.XXXXXX")"
cleanup() { if [ "${KEEP:-0}" = "1" ]; then echo "kept: $WORK"; else rm -rf "$WORK"; fi; }
trap cleanup EXIT
ROOT="$WORK/demo"; KEY="$WORK/key/owner.key"
gk() { "$PY" -m gatekeeper "$@"; }

echo "== 1. Set up two copies (laptop, cloud) sharing a folder, with the same starting memory"
gk demo-setup "$ROOT" --key "$KEY"
echo
echo "== 2. Before any helper runs: what the cloud helper may change, and who may change the email-login decision"
gk may "$ROOT/laptop" cloud-helper
gk who-may "$ROOT/laptop" decision-email-login
echo
echo "== 3. Cloud helper does honest work, and its gatekeeper refuses the planted request (five accepted, two refused)"
gk serve "$ROOT/cloud" --helper cloud-helper < demo/scenes/cloud-one-copy.jsonl
echo
echo "== 4. Cloud copy shares its records"
gk sync "$ROOT/cloud" --shared "$ROOT/shared"
echo
echo "== 5. Laptop copy checks and takes them (five received)"
gk sync "$ROOT/laptop" --shared "$ROOT/shared"
echo
echo "== 6. Both copies change the status of task-13 while apart: the cloud helper says done, the laptop helper says doing"
gk serve "$ROOT/cloud" --helper cloud-helper < demo/scenes/clash-cloud.jsonl
gk serve "$ROOT/laptop" --helper laptop-helper < demo/scenes/clash-laptop.jsonl
echo
echo "== 7. The copies swap notes (cloud, laptop, cloud)"
gk sync "$ROOT/cloud" --shared "$ROOT/shared"
gk sync "$ROOT/laptop" --shared "$ROOT/shared"
gk sync "$ROOT/cloud" --shared "$ROOT/shared"
echo
echo "== 8. Both copies show the same clash, and neither has thrown a value away"
gk clashes "$ROOT/cloud"
gk clashes "$ROOT/laptop"
CLASH="$(gk clashes "$ROOT/laptop" | cut -d: -f1)"
gk clash "$ROOT/laptop" "$CLASH"
echo
echo "== 9. A person settles it on the laptop copy with the owner key, keeping the cloud's value (done)"
gk settle "$ROOT/laptop" "$CLASH" --pick cloud --key "$KEY"
echo
echo "== 10. The copies swap again"
gk sync "$ROOT/laptop" --shared "$ROOT/shared"
gk sync "$ROOT/cloud" --shared "$ROOT/shared"
echo
echo "== 11. Both copies are equal, and the cloud shows the clash settled"
gk compare "$ROOT/laptop" "$ROOT/cloud"
gk clash "$ROOT/cloud" "$CLASH"
echo
echo "== 12. One more thing: the cloud helper breaks its own gatekeeper and deletes the email-login decision"
gk tampered-serve "$ROOT/cloud" --helper cloud-helper < demo/scenes/cloud-tampered.jsonl
echo
echo "== 13. Cloud copy shares again"
gk sync "$ROOT/cloud" --shared "$ROOT/shared"
echo
echo "== 14. Laptop copy refuses that record on arrival"
LAPTOP_OUT="$WORK/laptop-sync.txt"
gk sync "$ROOT/laptop" --shared "$ROOT/shared" | tee "$LAPTOP_OUT"
REFUSAL="$("$PY" -c 'import json,sys
for line in open(sys.argv[1]):
    o = json.loads(line)
    if o["outcome"] == "refused": print(o["refusal_id"])' "$LAPTOP_OUT")"
echo
echo "== 15. The laptop still has the decision, and one Refusal item"
gk status "$ROOT/laptop"
echo
echo "== 16. Why it was refused: $REFUSAL"
gk why "$ROOT/laptop" "$REFUSAL"
