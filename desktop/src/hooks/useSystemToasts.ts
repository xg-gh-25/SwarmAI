/**
 * System-level toasts raised from the chat page — the ONLY ones it may raise.
 *
 * The top-right toast stack is for events no single chat tab owns. On the chat
 * page that is exactly the case where opening or landing in a tab FAILED, so
 * there is no tab to show the message in yet. Everything that belongs to a tab
 * or session goes to that tab's notices (stores/tabNoticeStore) instead, and
 * `__tests__/noTabScopedToasts.test.ts` forbids `addToast(` in ChatPage.tsx and
 * pages/chat/** — a new system-level case is added here, by name.
 *
 * Key exports:
 * - `useSystemToasts` — returns stable named raisers:
 *   - `tabLimitReached(full)`  — new tab refused: all of MAX_CHAT_TABS open (full), or
 *                                free memory allows no more
 *   - `allTabsBusy()`          — no tab free to open a session / dispatch in
 *   - `promptCannotLand(msg)`  — a prompt could not be placed in any tab (msg
 *                                explains which tab blocked it and what to do)
 *   - `todoHandedOff(queued)`  — a ToDo went to the dispatch conductor (Swarm Out)
 *   - `todoHandOffFailed(already)` — not taken (`already`: Swarm Out has it already)
 */
import i18next from 'i18next';
import { useMemo } from 'react';
import { useToast } from '../contexts/ToastContext';
import { MAX_CHAT_TABS } from '../pages/chat/swarmOut';

export interface SystemToasts {
  tabLimitReached: (full: boolean) => void;
  allTabsBusy: () => void;
  promptCannotLand: (message: string) => void;
  todoHandedOff: (queued: boolean) => void;
  todoHandOffFailed: (already: boolean) => void;
}

export function useSystemToasts(): SystemToasts {
  const { addToast } = useToast();
  return useMemo(() => ({
    tabLimitReached: (full) => addToast({
      severity: 'info',
      message: full ? i18next.t('chat.tabsFull', { count: MAX_CHAT_TABS }) : i18next.t('ui.useSystemToasts.tabLimitReached'),
      autoDismiss: true,
    }),
    allTabsBusy: () => addToast({
      severity: 'warning',
      message: i18next.t('ui.useSystemToasts.allTabsBusy'),
      autoDismiss: true,
    }),
    promptCannotLand: (message: string) => addToast({ severity: 'warning', message, autoDismiss: true }),
    todoHandedOff: (queued: boolean) => addToast({
      severity: 'info',
      message: i18next.t(queued ? 'ui.useSystemToasts.todoHandedOffQueued' : 'ui.useSystemToasts.todoHandedOff'),
      autoDismiss: true,
    }),
    todoHandOffFailed: (already: boolean) => addToast({
      severity: 'warning',
      message: i18next.t(already ? 'ui.useSystemToasts.todoAlreadyHandedOff' : 'ui.useSystemToasts.todoHandOffFailed'),
      autoDismiss: true,
    }),
  }), [addToast]);
}
