# V2 probe, part b: refuse through permission.hook("evaluate"); tell by a synthetic message and by result content
C=/work/check; P=$C/probe/probe2.ts
bash $C/case.sh p2-deny-permission $C/scenario-deny.json "Please make hello.txt" $P PROBE_DENY=bash PROBE_DENY_MODE=permission
bash $C/case.sh p2-synthetic $C/scenario-edit.json "Please make hello.txt" $P PROBE_CONTEXT=PROBE-SYNTHETIC-CONTEXT PROBE_PROMPT_MODE=synthetic PROBE_RESULT=PROBE-RESULT-CONTENT PROBE_RESULT_FIELD=content
