/**
 * A run's, package's or plan's title as the Swarm Out board, its groups, Recently done and
 * the history show it. Pure.
 *
 * ``displayTitle`` strips one leading tracker token ``taskei#<uuid>`` (a 36-character
 * UUID) and the space after it: a task raised from a tracker carries its id in front of
 * its words, and that id is noise in a list read at a glance. Nothing else is touched; a
 * title that is only the token keeps it (an empty row would say less). The full title
 * stays in the element's ``title`` attribute wherever a shown title is cut.
 */
const TRACKER_ID = /^taskei#[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?: |$)/i;

export function displayTitle(title: string): string {
  const m = TRACKER_ID.exec(title);
  if (!m) return title;
  const rest = title.slice(m[0].length);
  return rest ? rest : title;
}
