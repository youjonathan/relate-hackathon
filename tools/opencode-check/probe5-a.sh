# V2 probe, part 5a: does a prompt sent from the idle hook after a delay still reach a session on the background service
C=/work/check; P=$C/probe/probe2.ts
bash $C/case.sh p5-idle-service-300 $C/scenario-idle.json "Say hi" $P PROBE_IDLE_PROMPT=PROBE-IDLE-WAKE PROBE_IDLE_DELAY=300 SERVE=1
bash $C/case.sh p5-idle-service-300-wait $C/scenario-idle.json "Say hi" $P PROBE_IDLE_PROMPT=PROBE-IDLE-WAKE PROBE_IDLE_DELAY=300 SERVE=1 SERVE_WAIT=15
