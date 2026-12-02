// The rules every suggestion must pass: the same as `validate` in src/gatekeeper/assistant.py.
// Throws SuggestionError with one plain line naming the first problem.
import { config } from "./config.js";

export class SuggestionError extends Error {}

const CONTROL = /[\u0000-\u0009\u000b-\u001f\u007f-\u009f]/; // category Cc, except newline
const chars = (s) => [...s].length; // count characters, as Python does

const isObject = (x) => x !== null && typeof x === "object" && !Array.isArray(x);

/** Strip the contract's whitespace (not JavaScript's own trim, which differs from Python's). */
export function strip(s) {
  const a = [...s];
  let start = 0, end = a.length;
  while (start < end && config.whitespace.has(a[start])) start++;
  while (end > start && config.whitespace.has(a[end - 1])) end--;
  return a.slice(start, end).join("");
}
/** Runs of the contract's whitespace become one space; the ends are dropped. */
export function squash(s) {
  const words = [];
  let word = "";
  for (const c of s) {
    if (config.whitespace.has(c)) { if (word) words.push(word); word = ""; } else word += c;
  }
  if (word) words.push(word);
  return words.join(" ");
}
const lowerAscii = (s) => s.replace(/[A-Z]/g, (c) => c.toLowerCase());

function text(s, name, cap, required, where = "") {
  const label = `${where}${name}`.replaceAll("_", " ");
  const value = s[name];
  if (typeof value !== "string") throw new SuggestionError(`the ${label} is missing or is not text`);
  if (CONTROL.test(value)) throw new SuggestionError(`the ${label} holds a control character`);
  const v = strip(value);
  if (required && !v) throw new SuggestionError(`the ${label} is empty`);
  if (chars(v) > cap) throw new SuggestionError(`the ${label} is longer than ${cap} characters`);
  return v;
}

function keys(obj, want, label) {
  if (!isObject(obj)) throw new SuggestionError(`${label} is not an object`);
  const have = Object.keys(obj);
  const extra = have.filter((k) => !want.includes(k)).sort();
  const missing = want.filter((k) => !have.includes(k)).sort();
  if (extra.length || missing.length) {
    throw new SuggestionError(
      `${label} has the wrong fields` +
        (extra.length ? ` (extra: ${extra.join(", ")})` : "") +
        (missing.length ? ` (missing: ${missing.join(", ")})` : ""));
  }
  return obj;
}

export function validate(suggestion, state, pasted) {
  const caps = config.caps;
  if (!isObject(suggestion)) throw new SuggestionError("the suggestion is not an object");
  if (typeof suggestion.fits !== "boolean") throw new SuggestionError("fits is missing or is not true or false");
  if (!suggestion.fits) {
    const why = text(suggestion, "why_not", caps.why_not, true);
    return { fits: false, why_not: why, sentence: "", reason: "", product: "", parts: [], new_parts: [] };
  }
  const s = keys(suggestion, ["fits", "why_not", "sentence", "reason", "product", "parts", "new_parts"], "the suggestion");
  const why = text(s, "why_not", caps.why_not, false);
  const sentence = text(s, "sentence", caps.sentence, true);
  const reason = text(s, "reason", caps.reason, true);
  const product = text(s, "product", caps.product, true);
  const squashed = squash(pasted);

  const quoteOf = (item, where) => {
    if (typeof item.quote !== "string") throw new SuggestionError(`the ${where}quote is missing or is not text`);
    if (CONTROL.test(item.quote)) return ""; // a quote never makes a suggestion fail: not found, so ''
    const q = strip(item.quote); // too long: not found, so ''
    return q && squashed.includes(squash(q)) ? q : "";
  };

  const mains = new Map(state.parts.filter((p) => p.under === null).map((p) => [p.id, p]));
  if (!Array.isArray(s.parts)) throw new SuggestionError("parts is not a list");
  const parts = [];
  const seen = new Set();
  s.parts.forEach((raw, idx) => {
    const i = idx + 1;
    const where = `part ${i}'s `;
    const item = keys(raw, ["part", "keep", "drop_reason", "quote"], `part ${i}`);
    let pid = item.part;
    if (typeof pid === "string" && !mains.has(pid)) {
      const same = [...mains.keys()].filter((id) => lowerAscii(id) === lowerAscii(pid));
      if (same.length === 1) pid = same[0]; // the same id in other capitals, when unambiguous
    }
    if (typeof pid !== "string" || !mains.has(pid)) throw new SuggestionError(`part ${i} is not one of the product's main parts`);
    if (seen.has(pid)) throw new SuggestionError(`the part '${mains.get(pid).name}' is listed more than once`);
    seen.add(pid);
    if (typeof item.keep !== "boolean") throw new SuggestionError(`${where}keep is not true or false`);
    const drop = text(item, "drop_reason", caps.drop_reason, !item.keep, where);
    if (item.keep && drop) throw new SuggestionError(`the part '${mains.get(pid).name}' stays but has a reason for going`);
    parts.push({ part: pid, keep: item.keep, drop_reason: drop, quote: quoteOf(item, where) });
  });
  for (const [pid, m] of mains) {
    if (!seen.has(pid)) throw new SuggestionError(`the part '${m.name}' is not listed; every main part must be`);
  }
  if (!Array.isArray(s.new_parts)) throw new SuggestionError("new_parts is not a list");
  if (s.new_parts.length > caps.new_parts_max) throw new SuggestionError(`more than ${caps.new_parts_max} new parts`);
  const taken = new Set(state.parts.map((p) => strip(p.name).toLowerCase()));
  const added = [];
  s.new_parts.forEach((raw, idx) => {
    const i = idx + 1;
    const where = `new part ${i}'s `;
    const item = keys(raw, ["title", "description", "quote"], `new part ${i}`);
    const title = text(item, "title", caps.title, true, where);
    if (taken.has(title.toLowerCase())) {
      throw new SuggestionError(`the new part '${title}' has the name of a part that exists or is added twice`);
    }
    taken.add(title.toLowerCase());
    added.push({ title, description: text(item, "description", caps.description, false, where), quote: quoteOf(item, where) });
  });
  if (parts.every((p) => p.keep) && !added.length && product === strip(state.product)) {
    throw new SuggestionError("it changes nothing: no part goes, none is added and the product statement is the same");
  }
  return { fits: true, why_not: why, sentence, reason, product, parts, new_parts: added };
}
