# Probe 7a: the real plugin with its send logged (result or error, with the time), to see what the in-hook send does under the background service.
C=/work/check; K=KIT_SRC=$C/fakekit
mkdir -p /out/fake
python3 - <<'PY'
s = open("/work/plugin/relate.ts").read()
old = "      await ctx.session.prompt({ sessionID: sid, text })\n    } catch {}"
new = ("      require_log('send-start')\n      const r = await ctx.session.prompt({ sessionID: sid, text })\n      require_log('send-result ' + JSON.stringify(r))\n    } catch (x) { require_log('send-error ' + String(x)) }")
assert old in s
s = s.replace(old, new)
s = s.replace("type Kit =", "import { appendFileSync } from 'node:fs'\nconst require_log = (m: string) => { try { appendFileSync('/out/fake/send.log', new Date().toISOString() + ' ' + m + '\\n') } catch {} }\ntype Kit =", 1)
s = s.replace('      try {\n        const sid = e.sessionID as string\n        startWaiter(sid, "Stop")', '      try {\n        const sid = e.sessionID as string\n        require_log("idle-hook")\n        startWaiter(sid, "Stop")')
s = s.replace("        if (a.block !== undefined) {\n          const text = a.block || \"stop\" // stand-in words (picks page): an empty Stop reason is sent as \"stop\"\n          wakes.set(sid, n + 1)\n          own.add(text)", "        require_log('stop-answer ' + JSON.stringify(a))\n        if (a.block !== undefined) {\n          const text = a.block || \"stop\" // stand-in words (picks page): an empty Stop reason is sent as \"stop\"\n          wakes.set(sid, n + 1)\n          own.add(text)", 1)
open("/tmp/relate-debug.ts", "w").write(s)
PY
echo '{"Stop":{"block":"FAKE-STOP-REASON-WAKE: a change was signed after your last step","times":1}}' > /out/fake/c3.json
bash $C/case.sh p7-stop-service $C/scenario-idle.json "Say hi" /tmp/relate-debug.ts $K SERVE=1 FAKE_HOOK_LOG=/out/fake/c3.log FAKE_HOOK_CONFIG=/out/fake/c3.json
