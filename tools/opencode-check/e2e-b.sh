C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
echo '{"PreToolUse":{"deny_tool":"Bash","reason":"FAKE-DENY-REASON: this helper was stopped by a signed change","deny_times":1}}' > /out/fake/b.json
bash $C/case.sh e2e-deny $C/scenario-deny.json "Please make hello.txt" /tmp/relate.ts $K FAKE_HOOK_LOG=/out/fake/b.log FAKE_HOOK_CONFIG=/out/fake/b.json
