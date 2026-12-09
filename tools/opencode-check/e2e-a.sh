C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
# (a) tell: SessionStart and prompt words reach every later request; the PostToolUse words are in the tool result and stay
echo '{"SessionStart":{"context":"FAKE-START-CONTEXT"},"UserPromptSubmit":{"context":"FAKE-PROMPT-CONTEXT"},"PostToolUse":{"context":"FAKE-POST-CONTEXT-ONCE","times":1}}' > /out/fake/a.json
bash $C/case.sh e2e-tell $C/v2-edit.json "Please make hello.txt" /tmp/relate.ts $K FAKE_HOOK_LOG=/out/fake/a.log FAKE_HOOK_CONFIG=/out/fake/a.json
