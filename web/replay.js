// The replay: fills an in-memory Relate database (the vendored WebAssembly build) with the statements
// a saved session's gatekeeper committed, step by step, and moves it to any step. No DOM; it runs in
// the browser and in node. The file format is `web/sessions/<name>/replay.json` (made by
// `python -m gatekeeper.webreplay`).

export class ReplayError extends Error {
  constructor(message, step = null, statement = null) {
    super(message);
    this.name = 'ReplayError';
    this.step = step;
    this.statement = statement;
  }
}

const VENDOR = 'vendor/relate-wasm/';

function show(text, n = 120) {
  text = String(text).replace(/\s+/g, ' ');
  return text.length <= n ? text : text.slice(0, n - 1) + '…';
}

// One statement through the engine: {columns, rows, stats, error}. The package gives engine errors
// in `error` and does not throw for them.
function execute(db, query, params) {
  const text = db.execute(query, params == null ? null : JSON.stringify(params));
  const out = JSON.parse(text);
  return { columns: out.columns || [], rows: out.rows || [], stats: out.stats || {}, error: out.error || null };
}

export function openReplay(relateModule, replay) {
  const db = new relateModule.RelateDb();
  const steps = replay.steps;
  let pos = -1; // the last step run
  let clean = true; // false after an engine error: the next seek starts again from empty

  function runStep(n) {
    for (const s of steps[n].statements) {
      let out;
      try {
        out = execute(db, s.q, s.p);
      } catch (e) {
        out = { error: String((e && e.message) || e) };
      }
      if (out.error) {
        clean = false;
        throw new ReplayError(`step ${n}: ${show(out.error)} (statement: ${show(s.q)})`, n, s.q);
      }
    }
    pos = n;
  }

  const replayer = {
    count: steps.length,
    close() {   // frees the database; the replay is not used after this
      db.free();
    },
    position: () => pos,
    seek(n) {
      if (!Number.isInteger(n) || n < 0 || n >= steps.length) {
        throw new ReplayError(`there is no step ${n} (steps 0 to ${steps.length - 1})`, n, null);
      }
      if (!clean || n < pos) {
        db.reset();
        pos = -1;
        clean = true;
      }
      while (pos < n) runStep(pos + 1);
    },
    stepAtTime(iso) {
      const t = Date.parse(iso);
      let found = 0;
      for (let i = 1; i < steps.length; i++) {
        if (Date.parse(steps[i].at) <= t) found = i;
        else break;
      }
      return found;
    },
    at: () => (pos < 0 ? null : steps[pos].at),
    rows(cypher, params) {
      const out = execute(db, cypher, params);
      if (out.error) throw new ReplayError(`${show(out.error)} (query: ${show(cypher)})`, pos, cypher);
      return out.rows;
    },
    run(cypher, params) {
      try {
        const out = execute(db, cypher, params);
        return { columns: out.columns, rows: out.rows, error: out.error, stats: out.stats };
      } catch (e) {
        return { columns: [], rows: [], error: String((e && e.message) || e), stats: {} };
      }
    },
    entries() {
      const out = [];
      for (let i = 0; i <= pos; i++) if (steps[i].entry) out.push(steps[i].entry);
      return out;
    },
    kinds() {
      for (let i = pos; i >= 0; i--) if (steps[i].kinds) return steps[i].kinds;
      return replay.kinds;
    },
    context(queries) {
      return {
        rows: (cypher, params) => replayer.rows(cypher, params),
        entries: replayer.entries(),
        now: replayer.at(),
        copy: replay.copy,
        kinds: replayer.kinds(),
        queries,
      };
    },
  };
  return replayer;
}

// `baseUrl` is the address of this file or of the web folder; the package is read from `vendor/`
// beside it.
export async function loadRelateBrowser(baseUrl = import.meta.url) {
  const relate = await import(new URL(VENDOR + 'relate.js', baseUrl).href);
  await relate.default({ module_or_path: new URL(VENDOR + 'relate_bg.wasm', baseUrl).href });
  return relate;
}

// For tests in node: `dir` is the package's folder (default: the vendored one beside this file).
export async function loadRelateNode(dir) {
  const { readFileSync } = await import('node:fs');
  const { fileURLToPath, pathToFileURL } = await import('node:url');
  const folder = dir ? pathToFileURL(dir.endsWith('/') ? dir : dir + '/') : new URL(VENDOR, import.meta.url);
  const relate = await import(new URL('relate.js', folder).href);
  relate.initSync({ module: readFileSync(fileURLToPath(new URL('relate_bg.wasm', folder))) });
  return relate;
}
