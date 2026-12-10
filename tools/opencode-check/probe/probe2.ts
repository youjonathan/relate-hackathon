// Logging plugin for the OpenCode V2 listener check: writes the real input of every V2 hook it is given as one JSON line in
// $PROBE_LOG, and tries each way of telling, refusing and waking, as the $PROBE_* variables say.
//   PROBE_DENY=tool          refuse that tool name (OpenCode's lower-case name); PROBE_DENY_MODE=throw (default: execute.before throws)
//                            or after (throw, and execute.after tries to replace the error with a plain result)
//                            or permission (execute.before remembers the call, permission.hook("evaluate") answers deny + message)
//   PROBE_PROMPT_MODE=text   the prompt hook appends PROBE_CONTEXT to prompt.text (default); `synthetic` calls session.synthetic instead
//   PROBE_RESULT=text        execute.after adds text to the tool's result (PROBE_RESULT_FIELD=output (default) or content: a text part added to the content list)
//   PROBE_IDLE_PROMPT=text   the experimental.idle hook sends that text with session.prompt (once)
//   PROBE_IDLE_DELAY=ms      the idle hook waits that long before sending (what a hook program's run costs)
//   PROBE_LIST=1             at the first tool call, log ctx.tool.list() and ctx.mcp.list() (what tells an MCP tool's server from its tool)
//   PROBE_SHELL_ENV=1        shell.hook("create.before") sets RELATE_HOOKS_SESSION in env (only when it can be told which session)
import { appendFileSync } from "node:fs"
import { execSync } from "node:child_process"

const LOG = process.env.PROBE_LOG || "/tmp/probe.log"
const log = (hook: string, data: unknown) => {
  try {
    appendFileSync(LOG, JSON.stringify({ t: new Date().toISOString(), hook, data }, (k, v) => (typeof v === "function" ? "[fn]" : typeof v === "bigint" ? String(v) : v)) + "\n")
  } catch {}
}

export default {
  id: "relate.probe2",
  async setup(ctx: any) {
    let parent = ""
    try { parent = execSync(`ps -o args= -p ${process.ppid}`, { encoding: "utf8" }).trim() } catch {}
    log("process", { argv: process.argv, ppid: process.ppid, parent })
    log("setup", { keys: Object.keys(ctx), location: ctx.location, app: ctx.app, options: ctx.options })
    const denied = new Map<string, string>()
    let idleSent = false
    const regs: any[] = []
    regs.push(await ctx.session.hook("prompt", async (e: any) => {
      log("session.prompt", e)
      if (process.env.PROBE_CONTEXT) {
        if ((process.env.PROBE_PROMPT_MODE || "text") === "text") e.prompt.text = e.prompt.text + "\n\n" + process.env.PROBE_CONTEXT
        else {
          try { log("synthetic-result", await ctx.session.synthetic({ sessionID: e.sessionID, text: process.env.PROBE_CONTEXT, resume: false })) } catch (x) { log("synthetic-error", String(x)) }
        }
      }
    }))
    regs.push(await ctx.session.hook("context", (e: any) => log("session.context", { sessionID: e.sessionID, agent: e.agent, nSystem: e.system.length, roles: e.messages.map((m: any) => m.role), tools: Object.keys(e.tools) })))
    regs.push(await ctx.session.hook("experimental.idle", async (e: any) => {
      log("session.idle-hook", e)
      if (process.env.PROBE_IDLE_PROMPT && !idleSent) {
        idleSent = true
        if (process.env.PROBE_IDLE_DELAY) await new Promise((r) => setTimeout(r, Number(process.env.PROBE_IDLE_DELAY)))
        try { log("idle-prompt-result", await ctx.session.prompt({ sessionID: e.sessionID, text: process.env.PROBE_IDLE_PROMPT })) } catch (x) { log("idle-prompt-error", String(x)) }
      }
    }))
    let listed = false
    regs.push(await ctx.tool.hook("execute.before", async (e: any) => {
      if (process.env.PROBE_LIST && !listed) {
        listed = true
        try { log("tool-list", (await ctx.tool.list()).map((t: any) => ({ ...t, schema: undefined, inputSchema: undefined, parameters: undefined, description: String(t.description ?? "").slice(0, 80) }))) } catch (x) { log("tool-list-error", String(x)) }
        try { log("mcp-list", await ctx.mcp.list()) } catch (x) { log("mcp-list-error", String(x)) }
      }
      log("tool.execute.before", { tool: e.tool, sessionID: e.sessionID, agent: e.agent, messageID: e.messageID, id: e.id, input: e.input, codemode: e.codemode })
      if (process.env.PROBE_DENY && e.tool === process.env.PROBE_DENY) {
        const mode = process.env.PROBE_DENY_MODE || "throw"
        if (mode === "after") denied.set(e.id, "PROBE-DENIED-AFTER: " + e.tool + " is refused by the probe")
        if (mode === "throw" || mode === "after") throw new Error("PROBE-DENIED: " + e.tool + " is refused by the probe")
        denied.set(e.id, "PROBE-DENIED-PERMISSION: " + e.tool + " is refused by the probe")
      }
    }))
    regs.push(await ctx.tool.hook("execute.after", async (e: any) => {
      log("tool.execute.after", { tool: e.tool, status: e.status, id: e.id, result: e.result, error: e.error })
      if (e.status === "error" && denied.has(e.id) && process.env.PROBE_DENY_MODE === "after") {   // try to turn the refusal into a plain result
        try { (e as any).status = "completed"; (e as any).result = { content: [{ type: "text", text: denied.get(e.id) }] } } catch (x) { log("after-set-error", String(x)) }
      }
      if (process.env.PROBE_RESULT && e.status === "completed") {
        const f = process.env.PROBE_RESULT_FIELD || "output"
        e.result = f === "content" ? { ...e.result, content: [...(Array.isArray(e.result?.content) ? e.result.content : []), { type: "text", text: process.env.PROBE_RESULT }] } : { ...e.result, output: String(e.result?.output ?? "") + "\n\n" + process.env.PROBE_RESULT }
      }
    }))
    regs.push(await ctx.permission.hook("evaluate", (e: any) => {
      log("permission.evaluate", e)
      const id = e.source?.id
      if (id && denied.has(id)) { e.effect = "deny"; e.message = denied.get(id) }
    }))
    regs.push(await ctx.shell.hook("create.before", (e: any) => {
      log("shell.create.before", e)
      if (process.env.PROBE_SHELL_ENV) e.env.RELATE_HOOKS_SESSION = "probe-env-set"
    }))
    const ac = new AbortController()
    void (async () => {
      try {
        for await (const ev of ctx.event.subscribe({ signal: ac.signal })) log("event", ev)
      } catch (x) { log("event-error", String(x)) }
    })()
    return async () => { log("cleanup", {}); ac.abort(); for (const r of regs) await r.dispose().catch(() => {}) }
  },
}
