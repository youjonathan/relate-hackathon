C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
# (c) a Stop block wakes the idle session: in a lone `opencode run --standalone` and with the background service up
echo '{"Stop":{"block":"FAKE-STOP-REASON-WAKE: a change was signed after your last step","times":1}}' > /out/fake/c1.json
bash $C/case.sh e2e-stop-standalone $C/scenario-idle.json "Say hi" /tmp/relate.ts $K FAKE_HOOK_LOG=/out/fake/c1.log FAKE_HOOK_CONFIG=/out/fake/c1.json
# its own fresh file: the fake hook program counts `times` down in the file, so a copy made after the first case would hold none
echo '{"Stop":{"block":"FAKE-STOP-REASON-WAKE: a change was signed after your last step","times":1}}' > /out/fake/c2.json
bash $C/case.sh e2e-stop-service $C/scenario-idle.json "Say hi" /tmp/relate.ts $K SERVE=1 FAKE_HOOK_LOG=/out/fake/c2.log FAKE_HOOK_CONFIG=/out/fake/c2.json
