# V2 probe, part 3c: a prompt from the idle hook with the background service up (the session stays reachable); the task tool's child session
C=/work/check; P=$C/probe/probe2.ts
bash $C/case.sh p3-idle-service $C/scenario-idle.json "Say hi" $P PROBE_IDLE_PROMPT=PROBE-IDLE-WAKE SERVE=1
bash $C/case.sh p3-task $C/v2-task.json "Use the task tool" $P
