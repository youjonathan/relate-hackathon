# V2 probe, part 4a: can execute.after turn a refusal into a plain tool result (so the model reads the words without OpenCode's error wrapper)
C=/work/check; P=$C/probe/probe2.ts
bash $C/case.sh p4-deny-after $C/v2-deny.json "Please make hello.txt" $P PROBE_DENY=shell PROBE_DENY_MODE=after
