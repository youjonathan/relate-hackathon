# V2 probe, part 3a: refuse by throwing, refuse through permission.hook("evaluate"), result text as a content part, shell env
C=/work/check; P=$C/probe/probe2.ts
bash $C/case.sh p3-deny-throw $C/v2-deny.json "Please make hello.txt" $P PROBE_DENY=shell
bash $C/case.sh p3-tell $C/v2-edit.json "Please make hello.txt" $P PROBE_CONTEXT=PROBE-PROMPT-CONTEXT PROBE_RESULT=PROBE-RESULT-WORDS PROBE_RESULT_FIELD=content PROBE_SHELL_ENV=1
