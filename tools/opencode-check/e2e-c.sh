C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
echo '{"Stop":{"block":"FAKE-STOP-REASON-WAKE: a change was signed after your last step","times":1}}' > /out/fake/c.json
bash $C/case.sh e2e-wake $C/scenario-idle.json "Say hi" /tmp/relate.ts $K SERVE=1 FAKE_HOOK_LOG=/out/fake/c.log FAKE_HOOK_CONFIG=/out/fake/c.json
