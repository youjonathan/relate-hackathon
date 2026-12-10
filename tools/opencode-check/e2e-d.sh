C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
# (d) idle wake: the stand-in `wait` exits 2 after 5 seconds while the session sits idle; no waiter in a lone `run --standalone`
echo '{"Wait":{"text":"FAKE-WAIT-WAKE: a change was signed while you were idle","delay":5,"times":1}}' > /out/fake/d1.json
bash $C/case.sh e2e-wake-service $C/scenario-idle.json "Say hi" /tmp/relate.ts $K SERVE=1 SERVE_WAIT=20 FAKE_HOOK_LOG=/out/fake/d1.log FAKE_HOOK_CONFIG=/out/fake/d1.json
cp /out/fake/d1.json /out/fake/d2.json
bash $C/case.sh e2e-wake-standalone $C/scenario-idle.json "Say hi" /tmp/relate.ts $K FAKE_HOOK_LOG=/out/fake/d2.log FAKE_HOOK_CONFIG=/out/fake/d2.json
