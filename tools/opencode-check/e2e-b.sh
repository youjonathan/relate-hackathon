C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
# (b) refuse: a denied shell call does not run and the model reads the reason; a deny with an empty reason refuses too
echo '{"PreToolUse":{"deny_tool":"Bash","reason":"FAKE-DENY-REASON: this helper was stopped by a signed change","deny_times":1}}' > /out/fake/b.json
bash $C/case.sh e2e-refuse $C/v2-deny.json "Please make hello.txt" /tmp/relate.ts $K FAKE_HOOK_LOG=/out/fake/b.log FAKE_HOOK_CONFIG=/out/fake/b.json
echo '{"PreToolUse":{"deny_tool":"Bash","reason":"","deny_times":1}}' > /out/fake/b2.json
bash $C/case.sh e2e-refuse-empty $C/v2-deny.json "Please make hello.txt" /tmp/relate.ts $K FAKE_HOOK_LOG=/out/fake/b2.log FAKE_HOOK_CONFIG=/out/fake/b2.json
