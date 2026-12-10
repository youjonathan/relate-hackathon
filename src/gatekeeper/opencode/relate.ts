// Relate's OpenCode plugin: the listener for an OpenCode agent (see README.md next to this file for the contract).
// Put it in a project's `.opencode/plugins/` (or `~/.config/opencode/plugins/`). It does nothing on a laptop with no Relate kit.
//
// It does not decide anything itself. At each moment it runs the hook program,
//   <python> -m gatekeeper.hooks run --copy DIR --mode MODE --person NAME --program opencode
// with one JSON object on stdin (the same field names as Claude Code's hooks), and turns the JSON answer into OpenCode's form:
//   additionalContext       -> after a prompt: added to the end of the person's message; after a tool call: added to that tool's
//                              result, so both stay in the conversation for every later request
//   permissionDecision deny -> the tool call does not run and the model gets the reason as the tool's result
//   decision block (Stop)   -> the idle session is sent the reason as a new user message, at most MAX_WAKES in a row
// and, for an idle session, a background `... gatekeeper.hooks wait` that sends its text as a new user message when it exits 2.
// A hook that fails, prints nothing or times out lets the work through, as Claude Code's does.
// One file, two forms: OpenCode 2.x loads `setup` (the V2 API of `@opencode/plugin`); OpenCode 1.x loads `server` (its own
// hooks). V1 hooks are not translated to V2 ones, so each form is written on its own API. No package is imported.
import { spawn, spawnSync } from "node:child_process"
import { existsSync, readFileSync } from "node:fs"
import { isAbsolute, join, resolve } from "node:path"

type Kit = { py: string; src: string; program: string; copy: string; mode: string; person: string; file: string }

const CALL_MS = 30_000
const END_MS = 3_000
const MAX_WAKES = 8 // wakes in a row (Stop blocks and waiter words together) that wake a session; a real user prompt starts the count again (as Claude Code's)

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
  return { py: v.PY, src: v.SRC, program: v.PROGRAM ?? "", copy: v.COPY, mode: v.MODE, person: v.PERSON ?? "", file }
}

// `run` or `wait`, with the kit's copy, mode and person, for OpenCode
function hookArgs(kit: Kit, sub: "run" | "wait"): string[] {
  return ["-m", "gatekeeper.hooks", sub, "--copy", kit.copy, "--mode", kit.mode, "--person", kit.person, "--program", "opencode"]
}

function hookEnv(kit: Kit): Record<string, string> {
  const env: Record<string, string> = { ...(process.env as Record<string, string>), PYTHONPATH: kit.src, DO_NOT_TRACK: "1", RELATE_KIT_FILE: kit.file }
  if (kit.program) env.RELATE_PROGRAM = kit.program
  else delete env.RELATE_PROGRAM
  return env
}

// Whether the kit's checkout knows `wait`, asked the way the shared launcher asks (`wait --help`): a checkout from before the
// waiting hook exits 2 with its usage text, which would be sent to the model as a prompt. A yes is kept; a no is asked again after a minute.
const knowsWait = new Map<string, { ok: boolean; at: number }>()
function checkoutKnowsWait(kit: Kit): Promise<boolean> {
  const key = `${kit.py}\0${kit.src}`
  const known = knowsWait.get(key)
  if (known && (known.ok || Date.now() - known.at < 60_000)) return Promise.resolve(known.ok)
  return new Promise((done) => {
    const finish = (ok: boolean) => {
      knowsWait.set(key, { ok, at: Date.now() })
      done(ok)
    }
    try {
      const child = spawn(kit.py, [...hookArgs(kit, "wait").slice(0, 3), "--help"], { env: hookEnv(kit), stdio: "ignore" })
      const timer = setTimeout(() => {
        child.kill()
        finish(false)
      }, CALL_MS)
      child.on("error", () => {
        clearTimeout(timer)
        finish(false)
      })
      child.on("close", (code) => {
        clearTimeout(timer)
        finish(code === 0)
      })
    } catch {
      finish(false)
    }
  })
}

type Answer = { context?: string; deny?: string; block?: string }

function runHook(kit: Kit, cwd: string, input: Record<string, unknown>, ms = CALL_MS): Promise<Answer> {
  return new Promise((done) => {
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
      child = spawn(kit.py, hookArgs(kit, "run"), { cwd, env: hookEnv(kit), stdio: ["pipe", "pipe", "ignore"] })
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
          deny: h.permissionDecision === "deny" ? String(h.permissionDecisionReason ?? "") || "refused" /* stand-in words (picks page) */ : undefined,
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
// 2.x calls the shell tool `shell` and the task tool `subagent`; 1.x `bash` and `task`.
const TOOL_NAMES: Record<string, string> = { shell: "Bash", subagent: "Task", bash: "Bash", write: "Write", edit: "Edit", multiedit: "MultiEdit", patch: "apply_patch", apply_patch: "apply_patch", read: "Read", glob: "Glob", grep: "Grep", list: "LS", webfetch: "WebFetch", task: "Task" }

function toolInput(args: any, directory: string): Record<string, unknown> {
  const a = args && typeof args === "object" ? { ...args } : {}
  const p = a.filePath ?? a.file_path ?? a.path
  if (typeof p === "string") a.file_path = isAbsolute(p) ? p : resolve(directory, p)
  return a
}

//// OpenCode 2.x: the V2 plugin API (`setup`)

async function setupV2(ctx: any): Promise<() => Promise<void>> {
  const directory: string = String(ctx.location?.directory ?? process.cwd())
  // the kit file is read at every call (as `.relate-hook` does at every hook), so a mode switched by `start` or a kit made
  // after OpenCode started is met at the next call; with no kit nothing is run
  const call = async (input: Record<string, unknown>, ms = CALL_MS): Promise<Answer> => {
    const kit = findKit(directory)
    return kit ? runHook(kit, directory, input, ms) : {}
  }
  const started = new Set<string>()
  const wakes = new Map<string, number>() // session id -> Stop blocks in a row that woke it
  const own = new Set<string>() // texts this plugin sent as new messages (a Stop reason or a waiter's words), told from a person's prompt
  const parents = new Map<string, string | null>() // session id -> parent session id (a task-tool child), asked of OpenCode once
  const pending = new Map<string, string>() // session id -> start words not yet delivered (the session began with a tool call)
  const bashSession = new Map<string, string>() // a bash command's text -> the session running it, for RELATE_HOOKS_SESSION
  const mcpTools = new Map<string, string>() // OpenCode's name for an MCP tool (`<server>_<tool>`) -> `mcp__<server>__<tool>`
  let mcpAt = 0
  const waiters = new Map<string, ReturnType<typeof spawn>>()
  const regs: Array<{ dispose: () => Promise<void> }> = []
  const ac = new AbortController()
  let closed = false

  const parentOf = async (sid: string): Promise<string | null> => {
    if (!parents.has(sid)) {
      try {
        const s: any = await ctx.session.get({ sessionID: sid })
        parents.set(sid, s?.parentID ?? null)
      } catch {
        return null
      }
    }
    return parents.get(sid) ?? null
  }
  // The name the hook program reads. OpenCode 2.x joins an MCP tool's server and tool names with `_`, which cannot be split back
  // (both may hold `_`), so the tool's own name and namespace come from `ctx.tool.list()` and the server's own name from `ctx.mcp.list()`
  // (a namespace is a server's name with every character but letters, digits, `_` and `-` made `_`). Read again when a name is not known
  // and the last read is over 5 seconds old, so a server connected later is met.
  const toolName = async (tool: string): Promise<string> => {
    if (TOOL_NAMES[tool]) return TOOL_NAMES[tool]
    if (!mcpTools.has(tool) && Date.now() - mcpAt > 5_000) {
      mcpAt = Date.now()
      try {
        const l: any = await ctx.mcp.list()
        const servers: string[] = (Array.isArray(l) ? l : (l?.data ?? [])).map((s: any) => String(s.name))
        for (const t of (await ctx.tool.list()) as any[]) {
          const ns = t.options?.namespace
          const server = typeof ns === "string" ? servers.find((n) => n.replace(/[^A-Za-z0-9_-]/g, "_") === ns) : undefined
          if (server !== undefined) mcpTools.set(t.id, `mcp__${server}__${t.name}`)
        }
      } catch {}
    }
    return mcpTools.get(tool) ?? tool
  }
  const base = async (sid: string, event: string) => {
    const p = await parentOf(sid)
    return { hook_event_name: event, session_id: sid, cwd: directory, ...(p ? { parent_session_id: p } : {}) }
  }

  // an idle session can be reached later only where OpenCode's server outlives the turn. `opencode run --standalone` starts a private
  // server (`serve --stdio`) as its own child and ends with the run; its parent's command line says `run`. The background service, a
  // `serve` and the terminal screen are not that.
  const oneShot = (): boolean => {
    if (!process.argv.includes("--stdio")) return false
    const ps = spawnSync("ps", ["-o", "args=", "-p", String(process.ppid)], { encoding: "utf8" })
    return ps.status === 0 && /\brun\b/.test(ps.stdout)
  }
  const reachable = !oneShot()
  const send = async (sid: string, text: string) => {
    try {
      await ctx.session.prompt({ sessionID: sid, text })
    } catch {}
  }
  // the top-level session of a session (itself when it has no parent): a task-tool child's shell calls are the parent's helper's
  const rootOf = async (sid: string): Promise<string> => {
    let cur = sid
    for (let i = 0; i < 10; i++) {
      const p = await parentOf(cur)
      if (!p) break
      cur = p
    }
    return cur
  }
  // one waiter per top-level session: the hook program's `wait` asks for news while the session is idle and exits 2 with the words.
  // A task-tool child gets none (it is the parent's helper, and a waiter of its own would register it as a helper and prompt it
  // after it finished); a checkout that does not know `wait` gets none (its usage text would be sent to the model); a session
  // already woken MAX_WAKES times in a row gets none (waiter wakes count with Stop wakes).
  const startWaiter = async (sid: string, event: string) => {
    if (closed || !reachable || (wakes.get(sid) ?? 0) >= MAX_WAKES) return
    if (await parentOf(sid)) return
    const kit = findKit(directory)
    if (!kit || !(await checkoutKnowsWait(kit))) return
    const old = waiters.get(sid)
    if (closed || (old && old.exitCode === null && !old.killed)) return
    let child: ReturnType<typeof spawn>
    try {
      child = spawn(kit.py, hookArgs(kit, "wait"), { cwd: directory, env: hookEnv(kit), stdio: ["pipe", "ignore", "pipe"] })
    } catch {
      return
    }
    waiters.set(sid, child)
    let err = ""
    child.stderr!.on("data", (d) => (err += d))
    child.on("error", () => {})
    child.on("close", (code) => {
      if (waiters.get(sid) === child) waiters.delete(sid)
      const text = err.trim()
      const n = wakes.get(sid) ?? 0
      if (code === 2 && text && !closed && n < MAX_WAKES) {
        wakes.set(sid, n + 1)
        own.add(text)
        void send(sid, text)
      }
    })
    child.stdin!.on("error", () => {})
    child.stdin!.end(JSON.stringify({ hook_event_name: event, session_id: sid, cwd: directory }))
  }

  // the first sight of a session: SessionStart, and the waiter. Returns the words to give the model.
  const begin = async (sid: string): Promise<string | undefined> => {
    if (started.has(sid)) return
    started.add(sid)
    let source = "startup"
    try {
      const m: any = await ctx.session.context({ sessionID: sid })
      if (Array.isArray(m) && m.length > 0) source = "resume"
    } catch {}
    const c = (await call({ ...(await base(sid, "SessionStart")), source })).context
    void startWaiter(sid, "SessionStart")
    return c
  }

  // a submitted prompt: the first of a session also starts the session. What the hook program says is added to the end of the
  // person's message, so it stays in the session's history and the model reads it at every later request.
  regs.push(
    await ctx.session.hook("prompt", async (e: any) => {
      try {
        const sid = e.sessionID as string
        const texts: string[] = []
        const held = pending.get(sid)
        if (held) {
          pending.delete(sid)
          texts.push(held)
        }
        const c0 = await begin(sid)
        if (c0) texts.push(c0)
        const prompt: string = e.prompt.text
        if (!own.has(prompt)) wakes.delete(sid) // a prompt that is not our own starts the Stop count again
        const c = (await call({ ...(await base(sid, "UserPromptSubmit")), prompt })).context
        if (c) texts.push(c)
        if (texts.length) e.prompt.text = `${prompt}\n\n${texts.join("\n\n")}` // stand-in words (picks page): only the blank lines between texts
      } catch {}
    }),
  )

  // before a tool call: a deny stops it (the reason is what the model reads as the tool's result)
  regs.push(
    await ctx.tool.hook("execute.before", async (e: any) => {
      const sid = e.sessionID as string
      const c0 = await begin(sid).catch(() => undefined)
      if (c0) pending.set(sid, [pending.get(sid), c0].filter(Boolean).join("\n\n"))
      const input = toolInput(e.input, directory)
      if ((e.tool === "shell" || e.tool === "bash") && typeof input.command === "string") bashSession.set(input.command, await rootOf(sid))
      const a = await call({ ...(await base(sid, "PreToolUse")), tool_name: await toolName(e.tool), tool_input: input, tool_use_id: e.id })
      if (a.deny !== undefined) throw new Error(a.deny)
    }),
  )

  // after a tool call: what changed is recorded by the hook program; what it says is added to the tool's result, which the
  // model reads at this and every later request
  regs.push(
    await ctx.tool.hook("execute.after", async (e: any) => {
      if (e.status !== "completed") return
      const sid = e.sessionID as string
      const r = e.result ?? {}
      // what the model reads is `content` (a text or a list of parts); `output` is the tool's own value
      const parts: any[] = typeof r.content === "string" ? [{ type: "text", text: r.content }] : Array.isArray(r.content) ? r.content : []
      const shown = parts.filter((p) => p?.type === "text").map((p) => p.text).join("\n")
      const a = await call({
        ...(await base(sid, "PostToolUse")),
        tool_name: await toolName(e.tool),
        tool_input: toolInput(e.input, directory),
        tool_response: { title: "", output: shown || (typeof r.output === "string" ? r.output : r.output === undefined ? "" : JSON.stringify(r.output)), metadata: r.metadata ?? {} },
        tool_use_id: e.id,
      })
      const extra = [pending.get(sid), a.context].filter(Boolean).join("\n\n")
      pending.delete(sid)
      if (extra) e.result = { ...r, content: [...parts, { type: "text", text: extra }] }
    }),
  )

  // an idle session: a Stop answer that blocks sends the reason as a new message; the waiter is armed
  regs.push(
    await ctx.session.hook("experimental.idle", async (e: any) => {
      try {
        const sid = e.sessionID as string
        void startWaiter(sid, "Stop")
        const n = wakes.get(sid) ?? 0
        if (n >= MAX_WAKES) return
        const a = await call({ ...(await base(sid, "Stop")), stop_hook_active: n > 0 })
        if (a.block !== undefined) {
          const text = a.block || "stop" // stand-in words (picks page): an empty Stop reason is sent as "stop"
          wakes.set(sid, n + 1)
          own.add(text)
          await send(sid, text)
        }
      } catch {}
    }),
  )

  // the helper's own shell commands know their session
  regs.push(
    await ctx.shell.hook("create.before", (e: any) => {
      let sid = bashSession.get(e.command)
      if (!sid && started.size === 1) sid = [...started][0]
      if (sid) e.env.RELATE_HOOKS_SESSION = sid
    }),
  )

  // a deleted session has ended
  void (async () => {
    try {
      for await (const ev of ctx.event.subscribe({ types: ["session.deleted"], signal: ac.signal })) {
        const sid = (ev as any)?.data?.sessionID ?? (ev as any)?.properties?.sessionID
        if (sid && started.delete(sid)) {
          waiters.get(sid)?.kill()
          await call(await base(sid, "SessionEnd"), END_MS)
        }
      }
    } catch {}
  })()

  // the plugin is unloaded (the server ends): the sessions it saw have ended
  return async () => {
    closed = true
    ac.abort()
    for (const w of waiters.values()) w.kill()
    for (const r of regs) await r.dispose().catch(() => {})
    await Promise.all([...started].map(async (sid) => call(await base(sid, "SessionEnd"), END_MS)))
  }
}

//// OpenCode 1.x: its own hooks (`server`)

async function serverV1(ctx: any) {
  const directory: string = ctx.directory ?? process.cwd()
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
    // after a tool call: what it says is added to the tool's result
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
          const text = a.block || "stop" // stand-in words (picks page): an empty Stop reason is sent as "stop"
          wakes.set(sid, n + 1)
          wakeText.set(sid, text)
          await ctx.client.session.promptAsync({ path: { id: sid }, body: { parts: [{ type: "text", text }] } })
        }
      } else if (event.type === "session.deleted") {
        await call(base(sid, "SessionEnd"), END_MS)
      }
    },
  }
}

export default {
  id: "relate.listener",
  setup: setupV2,
  server: serverV1,
}
