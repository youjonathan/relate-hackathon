C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
bash $C/case.sh probe-wake-plugin $C/scenario-idle.json "Say hi" $C/probe/probe.ts SERVE=1 PROBE_WAKE="PLUGIN-WAKE-WORDS"
