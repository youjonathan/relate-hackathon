# V2 probe, part c: a prompt sent from the idle hook, in a lone `run --standalone` and in a server that stays up
C=/work/check; P=$C/probe/probe2.ts
bash $C/case.sh p2-idle-standalone $C/scenario-idle.json "Say hi" $P PROBE_IDLE_PROMPT=PROBE-IDLE-WAKE
bash $C/case.sh p2-idle-serve $C/scenario-idle.json "Say hi" $P PROBE_IDLE_PROMPT=PROBE-IDLE-WAKE SERVE=1
