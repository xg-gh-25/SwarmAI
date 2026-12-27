/**
 * sendOutDestinations — where the person sends finished files: a name and one sentence of
 * what to do, both their own words, kept with the app's settings (`send_out_destinations`,
 * checked by backend routers/settings.py). They are only ever text put into the message box.
 *
 * Each change is made on the list as it is stored now, not on the one the menu shows, so a
 * second window's addition is not dropped.
 *
 * @exports Destination, DESTINATIONS_MAX, DESTINATION_NAME_MAX, DESTINATION_HOW_MAX,
 *   knownDestinations, loadDestinations, addDestination, removeDestination
 */
import { settingsService } from '../../../services/settings';

export interface Destination { name: string; how: string }

/** The limits of backend routers/settings.py. */
export const DESTINATIONS_MAX = 20;
export const DESTINATION_NAME_MAX = 40;
export const DESTINATION_HOW_MAX = 500;

let known: Destination[] = [];

const listOf = (config: Record<string, unknown>): Destination[] => {
  const list = config.sendOutDestinations;
  if (!Array.isArray(list)) throw new Error('this backend keeps no destinations');
  known = list as Destination[];
  return known;
};

/** The list as last read or stored: a menu opens with it while it is read again. */
export const knownDestinations = () => known;

export const loadDestinations = async () => listOf(await settingsService.getAPIConfiguration());

const store = async (list: Destination[]) =>
  listOf(await settingsService.updateAPIConfiguration({ sendOutDestinations: list }));

export const addDestination = async (d: Destination) => store([...await loadDestinations(), d]);

export async function removeDestination(d: Destination): Promise<Destination[]> {
  const list = await loadDestinations();
  const at = list.findIndex((x) => x.name === d.name && x.how === d.how);
  return at < 0 ? list : store(list.filter((_, i) => i !== at));
}
