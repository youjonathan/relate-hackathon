C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
# (h) a Stop answer that always blocks: the plugin must stop waking after 8
echo '{"Stop":{"block":"FAKE-LOOP-STOP: still not heard","times":1000}}' > /out/fake/h.json
bash $C/case.sh e2e-wake-cap $C/scenario-many.json "Say hi" /tmp/relate.ts $K SERVE=1 FAKE_HOOK_LOG=/out/fake/h.log FAKE_HOOK_CONFIG=/out/fake/h.json
