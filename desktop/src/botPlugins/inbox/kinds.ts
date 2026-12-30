/** What waits in the Inbox: who waits for an answer, and what is due within the week. */
import { waitWords, type WaitKind } from '../../components/bots/waits';

export const REPLY: WaitKind = { kind: 'reply', text: waitWords('reply'), look: { hue: 0, icon: 'chat' } };
export const DUE: WaitKind = { kind: 'due', text: waitWords('due'), look: { hue: 'soon', icon: 'event' } };
