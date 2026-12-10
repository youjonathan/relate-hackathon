# V2 probe, part 3b: refuse through permission.hook("evaluate") (run with --auto and without)
C=/work/check; P=$C/probe/probe2.ts
bash $C/case.sh p3-deny-permission $C/v2-deny.json "Please make hello.txt" $P PROBE_DENY=shell PROBE_DENY_MODE=permission
bash $C/case.sh p3-deny-permission-noauto $C/v2-deny.json "Please make hello.txt" $P PROBE_DENY=shell PROBE_DENY_MODE=permission NO_AUTO=1
