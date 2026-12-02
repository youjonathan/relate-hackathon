// Every number the relay uses, in one place. The text caps and the model come from contract.json.
import contract from "./contract.json" with { type: "json" };

export const contractData = contract;

export const config = {
  // How many requests one address may make in any 60 minutes (the address is CF-Connecting-IP).
  perAddressPerHour: 10,
  hourMs: 60 * 60 * 1000,
  // How many requests the whole relay answers per UTC day.
  totalPerDay: 200,
  // The largest request body, in bytes. Room for 20000 pasted characters and a 30000 character
  // product, even with every character written as a multi-byte or escaped one.
  maxBodyBytes: 200000,
  // Per-field caps on the product state, besides the contract's product_max_chars (whole state
  // text) and parts_max.
  maxIdChars: 200,
  maxNameChars: 200,
  maxDescriptionChars: 2000,
  maxIdeaChars: 500,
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
