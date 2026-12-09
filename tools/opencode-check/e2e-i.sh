C=/work/check; K=KIT_SRC=$C/fakekit
cp /work/plugin/relate.ts /tmp/relate.ts
mkdir -p /out/fake
# the task tool starts a child session: its hook JSON carries parent_session_id
echo '{}' > /out/fake/i.json
bash $C/case.sh e2e-task-parent $C/scenario-task.json "Use the task tool" /tmp/relate.ts $K FAKE_HOOK_LOG=/out/fake/i.log FAKE_HOOK_CONFIG=/out/fake/i.json
