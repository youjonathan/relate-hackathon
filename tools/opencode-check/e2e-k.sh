C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
# a deny with an empty reason still refuses
echo '{"PreToolUse":{"deny_tool":"Bash","reason":"","deny_times":1}}' > /out/fake/k.json
bash $C/case.sh e2e-deny-empty $C/scenario-deny.json "Please make hello.txt" /tmp/relate.ts $K FAKE_HOOK_LOG=/out/fake/k.log FAKE_HOOK_CONFIG=/out/fake/k.json
