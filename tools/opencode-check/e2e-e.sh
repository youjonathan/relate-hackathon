C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
# (e) RELATE_HOOKS_SESSION is in the environment of the helper's own shell call (the scenario writes it to envseen.txt)
echo '{}' > /out/fake/e.json
bash $C/case.sh e2e-env $C/v2-edit.json "Please make hello.txt" /tmp/relate.ts $K FAKE_HOOK_LOG=/out/fake/e.log FAKE_HOOK_CONFIG=/out/fake/e.json
