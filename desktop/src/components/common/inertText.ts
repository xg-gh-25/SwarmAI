/**
 * Whether the text under it is only to be read: what a chat's model was given ("What Swarm sees
 * in this chat"), which comes from anywhere. MarkdownRenderer lays it out and does nothing it
 * says: no picture is loaded, from here or elsewhere (its description stands there), no diagram
 * or formula is drawn, a path is its words. A web address opens on a click, as everywhere.
 * False everywhere else.
 *
 * @exports InertTextContext
 */
import { createContext } from 'react';

export const InertTextContext = createContext(false);
