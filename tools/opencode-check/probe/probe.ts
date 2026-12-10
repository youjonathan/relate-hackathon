// Logging plugin for the OpenCode listener check: writes the real input of every hook it is given as one JSON line in
// $PROBE_LOG, and can add system text, deny one tool, and wake the session from the plugin, as $PROBE_* variables say.
//   PROBE_SYSTEM=text   adds that text to the system prompt of every model request (experimental.chat.system.transform)
//   PROBE_DENY=tool     tool.execute.before throws for that tool name (the model gets the message)
//   PROBE_ASK_DENY=1    permission.ask answers "deny"
//   PROBE_MSGPART=text  chat.message pushes a text part with that text
//   PROBE_WAKE=text     on the first session.idle event, the plugin sends that text with client.session.prompt
import { appendFileSync } from "node:fs"

const LOG = process.env.PROBE_LOG || "/tmp/probe.log"
const log = (hook: string, data: unknown) => {
  try {
    appendFileSync(LOG, JSON.stringify({ t: new Date().toISOString(), hook, data }, (k, v) => (typeof v === "function" ? "[fn]" : v)) + "\n")
  } catch {}
}

export default {
  id: "relate.probe",
  server: async (input: any) => {
    log("plugin-load", { keys: Object.keys(input), directory: input.directory, worktree: input.worktree, serverUrl: String(input.serverUrl) })
    let woke = false
    return {
      event: async ({ event }: any) => {
        log("event", event)
        if (event?.type === "session.idle" && process.env.PROBE_WAKE && !woke) {
          woke = true
          const sessionID = event.properties?.sessionID
          try {
            const r = await input.client.session.prompt({
              path: { id: sessionID },
              body: { parts: [{ type: "text", text: process.env.PROBE_WAKE }] },
            })
            log("wake-result", { ok: true, keys: Object.keys(r || {}), status: r?.response?.status })
          } catch (e: any) {
            log("wake-result", { ok: false, error: String(e) })
          }
        }
      },
      "chat.message": async (i: any, o: any) => {
        log("chat.message", { input: i, output: o })
        if (process.env.PROBE_MSGPART) {
          o.parts.push({ id: "prt_probe" + Date.now(), sessionID: i.sessionID, messageID: o.message.id, type: "text", text: process.env.PROBE_MSGPART, synthetic: true })
        }
      },
      "chat.params": async (i: any, o: any) => log("chat.params", { sessionID: i.sessionID, agent: i.agent, output: o }),
      "experimental.chat.system.transform": async (i: any, o: any) => {
        log("system.transform", { input: { sessionID: i.sessionID, model: i.model?.id }, systemCount: o.system.length })
        if (process.env.PROBE_SYSTEM) o.system.push(process.env.PROBE_SYSTEM)
      },
      "experimental.chat.messages.transform": async (i: any, o: any) => log("messages.transform", { count: o.messages.length, roles: o.messages.map((m: any) => m.info.role) }),
      "tool.execute.before": async (i: any, o: any) => {
        log("tool.execute.before", { input: i, output: o })
        if (process.env.PROBE_DENY && i.tool === process.env.PROBE_DENY) throw new Error("PROBE-DENIED: " + i.tool + " is refused by the probe")
      },
      "tool.execute.after": async (i: any, o: any) => log("tool.execute.after", { input: i, output: o }),
      "permission.ask": async (i: any, o: any) => {
        log("permission.ask", { input: i, output: o })
        if (process.env.PROBE_ASK_DENY) o.status = "deny"
      },
      "shell.env": async (i: any, o: any) => log("shell.env", { input: i }),
      "command.execute.before": async (i: any) => log("command.execute.before", i),
    }
  },
}
