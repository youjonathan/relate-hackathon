# The same plugin file on OpenCode 1.19.6 (run with OC_VERSION=1.19.6): tell and refuse, with V1's tool names and the 12/6 scenarios.
# The first start in a fresh folder stalls about 3 minutes on 1.x, so each case gets a long limit and the two run in turn.
C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
echo '{"SessionStart":{"context":"FAKE-START-CONTEXT"},"UserPromptSubmit":{"context":"FAKE-PROMPT-CONTEXT"},"PostToolUse":{"context":"FAKE-POST-CONTEXT-ONCE","times":1},"PreToolUse":{"deny_tool":"Bash","reason":"FAKE-DENY-REASON: this helper was stopped by a signed change","deny_times":1}}' > /out/fake/v1.json
bash $C/case.sh v1-tell-and-refuse $C/scenario-edit.json "Please make hello.txt" /tmp/relate.ts $K RUN_TIMEOUT=400 FAKE_HOOK_LOG=/out/fake/v1.log FAKE_HOOK_CONFIG=/out/fake/v1.json
