C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
bash $C/case.sh probe-deny $C/scenario-deny.json "Please make hello.txt" $C/probe/probe.ts PROBE_DENY=bash
