// String handling that must behave like Python's, so both versions accept the same input and
// word their errors alike.

/** str.isspace(). Differs from JavaScript's trim(): no U+FEFF, but U+001C-U+001F and U+0085. */
const SPACE = /[\t-\r\x1c- \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/;

export function strip(s: string): string {
  let start = 0;
  let end = s.length;
  while (start < end && SPACE.test(s.charAt(start))) start++;
  while (end > start && SPACE.test(s.charAt(end - 1))) end--;
  return s.slice(start, end);
}

export function words(s: string): string[] {
  return s.split(new RegExp(SPACE, "g")).filter(Boolean);
}

export const MAX_TEXT_LENGTH = 200;

/** `s`, or a RangeError when it has more than 200 characters (code points, as Python counts). */
export function short(s: string, what: string): string {
  if (s.length > MAX_TEXT_LENGTH && [...s].length > MAX_TEXT_LENGTH) {
    throw new RangeError(`${what} is longer than ${MAX_TEXT_LENGTH} characters`);
  }
  return s;
}

/** repr(): a quoted string with non-printable characters escaped; other values as text. */
export function repr(value: unknown): string {
  if (typeof value !== "string") return String(value);
  const quote = value.includes("'") && !value.includes('"') ? '"' : "'";
  const escapes: Record<string, string> = { "\n": "\\n", "\r": "\\r", "\t": "\\t", "\\": "\\\\" };
  let out = quote;
  for (const ch of value) {
    if (ch === quote) out += "\\" + ch;
    else if (Object.hasOwn(escapes, ch)) out += escapes[ch];
    else if (ch !== " " && /[\p{C}\p{Z}]/u.test(ch)) {
      const code = ch.codePointAt(0) as number;
      const [letter, width] = code < 0x100 ? ["x", 2] : code < 0x10000 ? ["u", 4] : ["U", 8];
      out += `\\${letter}${code.toString(16).padStart(width as number, "0")}`;
    } else out += ch;
  }
  return out + quote;
}
