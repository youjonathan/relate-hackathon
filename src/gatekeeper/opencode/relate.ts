// Relate's OpenCode plugin: the listener for an OpenCode agent (see README.md next to this file for the contract).
// Put it in a project's `.opencode/plugins/` (or `~/.config/opencode/plugins/`). It does nothing on a laptop with no Relate kit.
//
// It does not decide anything itself. At each moment it runs the hook program,
//   <python> -m gatekeeper.hooks run --copy DIR --mode MODE --person NAME --program opencode
// with one JSON object on stdin (the same field names as Claude Code's hooks), and turns the JSON answer into OpenCode's form:
//   additionalContext      -> after a prompt: a synthetic part of the user's message; after a tool call: added to that tool's result,
//                             so both stay in the conversation for every later request
//   permissionDecision deny -> the tool call throws, so it does not run and the model gets the reason as the tool's error
//   decision block (Stop)   -> the idle session is woken with the reason as a new user message (client.session.promptAsync),
//                             at most MAX_WAKES in a row, never after the person aborted
// A hook that fails, prints nothing or times out lets the work through, as Claude Code's does.
import { spawn, spawnSync } from "node:child_process"
import { existsSync, readFileSync } from "node:fs"
import { isAbsolute, join, resolve } from "node:path"

type Kit = { py: string; src: string; program: string; copy: string; mode: string; person: string }

const CALL_MS = 30_000
const END_MS = 3_000
const MAX_WAKES = 8 // Stop blocks in a row that wake a session; a real user prompt starts the count again (as Claude Code's)

// The kit file the way `.relate-hook` finds it: `relate-kit.env` in the git common folder, lines `RELATE_NAME='value'`.
function findKit(dir: string): Kit | null {
  const g = spawnSync("git", ["-C", dir, "rev-parse", "--git-common-dir"], { encoding: "utf8" })
  if (g.status !== 0) return null
  const common = resolve(dir, g.stdout.trim())
  const file = join(common, "relate-kit.env")
  if (!existsSync(file)) return null
  const v: Record<string, string> = {}
  for (const line of readFileSync(file, "utf8").split("\n")) {
    const m = /^RELATE_([A-Z]+)='((?:[^']|'\\'')*)'$/.exec(line)
    if (m) v[m[1]] = m[2].replace(/'\\''/g, "'")
  }
  if (!v.PY || !v.SRC || !v.COPY || !v.MODE || !existsSync(v.PY) || !existsSync(join(v.SRC, "gatekeeper"))) return null
  return { py: v.PY, src: v.SRC, program: v.PROGRAM ?? "", copy: v.COPY, mode: v.MODE, person: v.PERSON ?? "" }
}

type Answer = { context?: string; deny?: string; block?: string }

function runHook(kit: Kit, cwd: string, input: Record<string, unknown>, ms = CALL_MS): Promise<Answer> {
  return new Promise((done) => {
    const args = ["-m", "gatekeeper.hooks", "run", "--copy", kit.copy, "--mode", kit.mode, "--person", kit.person, "--program", "opencode"]
    const env: Record<string, string> = { ...(process.env as Record<string, string>), PYTHONPATH: kit.src, DO_NOT_TRACK: "1" }
    if (kit.program) env.RELATE_PROGRAM = kit.program
    else delete env.RELATE_PROGRAM
    let out = ""
    let settled = false
    const finish = (a: Answer) => {
      if (!settled) {
        settled = true
        done(a)
      }
    }
    let child
    try {
      child = spawn(kit.py, args, { cwd, env, stdio: ["pipe", "pipe", "ignore"] })
    } catch {
      return finish({})
    }
    const timer = setTimeout(() => {
      child.kill()
      finish({})
    }, ms)
    child.stdout.on("data", (d) => (out += d))
    child.on("error", () => finish({}))
    child.on("close", () => {
      clearTimeout(timer)
      try {
        const j = JSON.parse(out)
        const h = j.hookSpecificOutput ?? {}
        finish({
          context: typeof h.additionalContext === "string" ? h.additionalContext : undefined,
          deny: h.permissionDecision === "deny" ? String(h.permissionDecisionReason ?? "") || "refused" : undefined,
          block: j.decision === "block" ? String(j.reason ?? "") : undefined,
        })
      } catch {
        finish({})
      }
    })
    child.stdin.on("error", () => {})
    child.stdin.end(JSON.stringify(input))
  })
}

// OpenCode's tool names (lower case) -> the names Claude Code's hook inputs use, so the hook program's own file and
// action-class code reads them unchanged. The input keeps OpenCode's own fields too, with `file_path` added.
const TOOL_NAMES: Record<string, string> = { bash: "Bash", write: "Write", edit: "Edit", multiedit: "MultiEdit", patch: "Edit", apply_patch: "Edit", read: "Read", glob: "Glob", grep: "Grep", list: "LS", webfetch: "WebFetch", task: "Task" }

function toolInput(args: any, directory: string): Record<string, unknown> {
  const a = args && typeof args === "object" ? { ...args } : {}
  const p = a.filePath ?? a.file_path ?? a.path
  if (typeof p === "string") a.file_path = isAbsolute(p) ? p : resolve(directory, p)
  return a
}

export default {
  id: "relate.listener",
  server: async (ctx: any) => {
    const directory: string = ctx.directory ?? process.cwd()
    // the kit file is read at every call (as `.relate-hook` does at every hook), so a mode switched by `start` or a kit made
    // after OpenCode started is met at the next call; with no kit nothing is run
    const call = async (input: Record<string, unknown>, ms = CALL_MS): Promise<Answer> => {
      const kit = findKit(directory)
      return kit ? runHook(kit, directory, input, ms) : {}
    }
    const started = new Set<string>()
    const wakes = new Map<string, number>() // session id -> Stop blocks in a row that woke it
    const wakeText = new Map<string, string>() // session id -> the text of the last wake-up (to tell it from a person's prompt)
    const aborted = new Set<string>() // sessions whose last turn the person aborted: their next idle is not woken
    const parents = new Map<string, string>() // session id -> parent session id (task-tool children), from OpenCode's own events
    const base = (sid: string, event: string) => ({
      hook_event_name: event,
      session_id: sid,
      cwd: directory,
      ...(parents.has(sid) ? { parent_session_id: parents.get(sid) } : {}),
    })
    const seq = { n: 0 }
    const part = (sid: string, mid: string, text: string) => ({ id: `prt_relate${Date.now().toString(36)}${seq.n++}`, sessionID: sid, messageID: mid, type: "text", text, synthetic: true })
    return {
      // a submitted prompt: the first one of a session also starts the session. What the hook program says goes into the user's
      // message as a synthetic text part, so it stays in the session's history and the model reads it at every later step.
      "chat.message": async (i: any, o: any) => {
        const sid = i.sessionID as string
        const texts: string[] = []
        if (!started.has(sid)) {
          started.add(sid)
          const c = (await call(base(sid, "SessionStart"))).context
          if (c) texts.push(c)
        }
        const prompt = (o.parts ?? []).filter((p: any) => p.type === "text" && !p.synthetic).map((p: any) => p.text).join("\n")
        if (wakeText.get(sid) !== prompt) wakes.delete(sid) // a prompt that is not our own wake-up starts the count again
        aborted.delete(sid)
        const c = (await call({ ...base(sid, "UserPromptSubmit"), prompt })).context
        if (c) texts.push(c)
        for (const t of texts) o.parts.push(part(sid, o.message.id, t))
      },
      // before a tool call: a deny throws (the reason is what the model reads as the tool's result)
      "tool.execute.before": async (i: any, o: any) => {
        const a = await call({
          ...base(i.sessionID, "PreToolUse"),
          tool_name: TOOL_NAMES[i.tool] ?? i.tool,
          tool_input: toolInput(o.args, directory),
          tool_use_id: i.callID,
        })
        if (a.deny !== undefined) throw new Error(a.deny)
      },
      // after a tool call: what changed is recorded by the hook program; what it says is added to the tool's result, which the
      // model reads at this and every later request
      "tool.execute.after": async (i: any, o: any) => {
        const a = await call({
          ...base(i.sessionID, "PostToolUse"),
          tool_name: TOOL_NAMES[i.tool] ?? i.tool,
          tool_input: toolInput(i.args, directory),
          tool_response: { title: o.title, output: o.output, metadata: o.metadata },
          tool_use_id: i.callID,
        })
        if (a.context) o.output = `${o.output ?? ""}\n\n${a.context}`
      },
      // the plugin is unloaded (the server ends): the sessions it saw have ended
      dispose: async () => {
        await Promise.all([...started].map((sid) => call(base(sid, "SessionEnd"), END_MS)))
      },
      // an idle session: a Stop answer that blocks wakes it with the reason; a deleted session ends
      event: async ({ event }: any) => {
        const info = event?.properties?.info
        if (info?.id && info.parentID) parents.set(info.id, info.parentID)
        const sid = event?.properties?.sessionID ?? info?.id
        if (!sid) return
        if (event.type === "session.error") {
          if (event.properties?.error?.name === "MessageAbortedError") aborted.add(sid)
        } else if (event.type === "session.idle") {
          if (aborted.delete(sid)) return // the person stopped the turn: not woken
          const n = wakes.get(sid) ?? 0
          if (n >= MAX_WAKES) return
          const a = await call({ ...base(sid, "Stop"), stop_hook_active: n > 0 })
          if (a.block !== undefined) {
            const text = a.block || "stop"
            wakes.set(sid, n + 1)
            wakeText.set(sid, text)
            await ctx.client.session.promptAsync({ path: { id: sid }, body: { parts: [{ type: "text", text }] } })
          }
        } else if (event.type === "session.deleted") {
          await call(base(sid, "SessionEnd"), END_MS)
        }
      },
    }
  },
}
