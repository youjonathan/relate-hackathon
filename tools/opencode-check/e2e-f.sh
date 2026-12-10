C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
# (f) no kit file at the start; the first shell call makes it; the hooks run from the next moment on
echo '{}' > /out/fake/f.json
bash $C/case.sh e2e-late-kit $C/v2-latekit.json "Make the kit" /tmp/relate.ts $K KIT_LATE=1 FAKE_HOOK_LOG=/out/fake/f.log FAKE_HOOK_CONFIG=/out/fake/f.json
