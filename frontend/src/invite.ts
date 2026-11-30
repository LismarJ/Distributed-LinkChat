// What "Copy invite code" copies and "New chat" accepts: the invite code, with
// the sender's chosen name in front when they set one ("Lianet: b686…").
// The name is a convenience for whoever adds you, used as their nickname for
// you; it is not checked and never sent to the relays. The code is the identity.

const CODE = /[0-9a-f]{64}/i;
const NAME_MAX = 40;
const SEPARATORS = /^[\s:·|<>"'-]+|[\s:·|<>"'-]+$/g;

export function formatInvite(code: string, name: string): string {
  const clean = name.trim().slice(0, NAME_MAX);
  return clean ? `${clean}: ${code}` : code;
}

/** The code and the name in a pasted invite. `code` is null if there is none. */
export function parseInvite(text: string): { code: string | null; name: string } {
  const match = CODE.exec(text);
  if (!match) return { code: null, name: "" };
  const name = text.slice(0, match.index).replace(SEPARATORS, "").slice(0, NAME_MAX);
  return { code: match[0].toLowerCase(), name };
}

/** A short, readable piece of a code, for contacts you have not named: #B686·CB7E. */
export function shortCode(code: string): string {
  return `#${code.slice(0, 4)}·${code.slice(4, 8)}`.toUpperCase();
}
