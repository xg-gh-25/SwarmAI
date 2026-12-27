/**
 * wellFormed — text that can be stored and sent: half of an emoji (a lone UTF-16 surrogate,
 * which a cut in the wrong place or a page's script can make) is in no encoding, and one of
 * them makes the backend refuse everything it comes with.
 *
 * @exports wellFormed, cutText
 */
export const wellFormed = (t: string) =>
  t.replace(/[\ud800-\udbff][\udc00-\udfff]|[\ud800-\udfff]/g, (m) => (m.length === 2 ? m : '\ufffd'));

/** At most `max` UTF-16 units, "…" for what is missing, never half a character. */
export const cutText = (t: string, max: number) =>
  (t.length > max ? `${t.slice(0, max - 1).replace(/[\ud800-\udbff]$/, '')}…` : t);
