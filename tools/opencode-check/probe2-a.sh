# V2 probe, part a: tell by prompt text and by result text, shell env; then refuse by throwing
C=/work/check; P=$C/probe/probe2.ts
opencode serve --help 2>&1 | head -30 > /out/serve-help.txt; opencode service --help 2>&1 | head -30 > /out/service-help.txt
bash $C/case.sh p2-tell $C/scenario-edit.json "Please make hello.txt" $P PROBE_CONTEXT=PROBE-PROMPT-CONTEXT PROBE_RESULT=PROBE-RESULT-WORDS PROBE_SHELL_ENV=1
bash $C/case.sh p2-deny-throw $C/scenario-deny.json "Please make hello.txt" $P PROBE_DENY=bash
