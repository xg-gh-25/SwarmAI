/**
 * The place in the bar above the content (pages/chat ChatHeader) where an open page puts
 * its tabs and its own controls: the bar takes the tab strip's row and carries the page's
 * name and colour, the page keeps the state (OverlayHost).
 */
import { createDomSlot } from '../../utils/domSlot';

export const pageBar = createDomSlot();

/** The page's name was clicked: a surface with more than one view goes to its first one
 *  (Bots, Outputs, All Brains, the Settings list). It changes what is shown and nothing
 *  else: text typed there stays. */
export const PAGE_HOME_EVENT = 'swarm:page-home';
