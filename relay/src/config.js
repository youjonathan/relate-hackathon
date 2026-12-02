// Every number the relay uses, in one place. The text caps and the model come from contract.json.
import contract from "./contract.json" with { type: "json" };

export const contractData = contract;

export const config = {
  // How many requests one address may make in any 60 minutes (the address is CF-Connecting-IP).
  perAddressPerHour: 10, // one IPv4 address, or one IPv6 /64 (its first 64 bits)
  hourMs: 60 * 60 * 1000,
  // How many requests the whole relay answers per UTC day.
  totalPerDay: 100,
  // The largest request body, in bytes (from the contract): 20000 pasted characters and a 30000
  // character state, at up to 6 bytes a character (a control character is written as \u00XX),
  // plus the JSON around them. The page server sends UTF-8, so no real request is larger.
  maxBodyBytes: contract.limits.max_body_bytes,
  // Per-field caps on the product state (from the contract), besides product_max_chars (the whole
  // state text) and parts_max.
  maxIdChars: contract.state_limits.id,
  maxNameChars: contract.state_limits.name,
  maxDescriptionChars: contract.state_limits.description,
  maxIdeaChars: contract.state_limits.idea,
  maxProductFieldChars: contract.state_limits.product,
  // What counts as whitespace: the contract's one definition, the same as in assistant.py.
  whitespace: new Set(contract.whitespace),
  // Wait this long for Anthropic before giving up.
  anthropicTimeoutMs: 150000,
  anthropicUrl: "https://api.anthropic.com/v1/messages",
  // The one name of the Durable Object that holds the counters.
  counterName: "counters",

  // From the contract.
  model: contract.model,
  anthropicVersion: contract.anthropic_version,
  maxTokens: contract.max_tokens,
  pastedMaxChars: contract.limits.pasted_max_chars,
  productMaxChars: contract.limits.product_max_chars,
  partsMax: contract.limits.parts_max,
  caps: contract.suggestion_limits,
};
