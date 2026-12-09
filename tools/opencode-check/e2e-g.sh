C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
# (g) the task tool starts a child session: its hook JSON carries parent_session_id
echo '{}' > /out/fake/g.json
bash $C/case.sh e2e-task-parent $C/v2-task.json "Use the task tool" /tmp/relate.ts $K FAKE_HOOK_LOG=/out/fake/g.log FAKE_HOOK_CONFIG=/out/fake/g.json
