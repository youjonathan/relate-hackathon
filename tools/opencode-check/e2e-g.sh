C=/work/check
bash $C/case.sh probe-ask-deny $C/scenario-ask.json "Write /tmp/outside-relate-check.txt" $C/probe/probe.ts NO_AUTO=1 PROBE_ASK_DENY=1 RUN_TIMEOUT=300
bash $C/case.sh probe-ask-allow $C/scenario-ask.json "Write /tmp/outside-relate-check.txt" $C/probe/probe.ts NO_AUTO=1 RUN_TIMEOUT=300 STANDIN_PORT=19002
