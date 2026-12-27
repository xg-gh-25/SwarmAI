/**
 * chatTabContext — the chat tab a message is shown in (ChatPage provides it). None in a chat
 * read on a page: a file opened from there belongs to the page (places/PageCanvas).
 *
 * @exports ChatTabContext
 */
import { createContext } from 'react';

export const ChatTabContext = createContext<string | undefined>(undefined);
