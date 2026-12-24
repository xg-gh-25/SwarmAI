/**
 * Tells the person through the operating system when a chat needs them or long work has
 * ended while they are in another app: wires the page's task states to ./stateNotifications
 * (when, and in which words) and services/systemNotifications (the setting, the system).
 * Desktop only.
 *
 * What the tabs say is the present only once a whole read of the sessions was sent after the
 * backend came up or came back, so that read is asked for once each time.
 *
 * @exports useStateNotifications
 */
import { useEffect, useReducer, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { chatService } from '../../services/chat';
import { notificationsOn, notifyPerson, notificationsSupported, windowFocused } from '../../services/systemNotifications';
import { messageStoreRegistry } from '../../stores/MessageStore';
import { sessionWorkStore } from '../../stores/sessionWorkStore';
import type { BackendStatus } from '../../types';
import { createStateNotifier, lastPersonMessage, noticeText, type WatchedTab } from './stateNotifications';
import { isHiveTab } from './swarmOut';
import { readLastTurn } from './taskState';
import type { TabTaskState } from './useTaskStates';

const timeOf = (iso: string | undefined): number | null => {
  const at = Date.parse(iso ?? '');
  return Number.isNaN(at) ? null : at;
};

function watched({ tabId, sessionId, title, state }: TabTaskState): WatchedTab {
  const messages = messageStoreRegistry.get(tabId)?.getSnapshot() ?? [];
  const asked = lastPersonMessage(messages);
  return {
    tabId, sessionId, title, state,
    // a stored message's time has no zone: right on the machine that wrote it, so not a Hive's
    asked: asked && { key: asked.key, at: isHiveTab(tabId) ? null : timeOf(asked.timestamp) },
    endedAt: timeOf(readLastTurn(messages)?.at),
  };
}

export function useStateNotifications(states: Record<string, TabTaskState>, backend: BackendStatus): void {
  const { t } = useTranslation();
  const tRef = useRef(t);
  useEffect(() => { tRef.current = t; }, [t]);
  const supported = notificationsSupported();
  const up = supported && (backend === 'connected' || backend === 'degraded');
  const upSinceRef = useRef<number | null>(null);
  const notifierRef = useRef<ReturnType<typeof createStateNotifier> | null>(null);
  const [news, onNews] = useReducer((n: number) => n + 1, 0);

  useEffect(() => {
    if (!supported) return undefined;
    const notifier = createStateNotifier({
      focused: windowFocused,
      on: notificationsOn,
      send: (notices) => {
        const { title, body } = noticeText(tRef.current, notices);
        void notifyPerson(title, body);
      },
    });
    notifierRef.current = notifier;
    return () => { notifierRef.current = null; notifier.dispose(); };
  }, [supported]);

  useEffect(() => {
    if (!up) return undefined;
    const since = Date.now();
    upSinceRef.current = since;
    // the awaited read may change no state: this renders all the same
    const off = sessionWorkStore.subscribe(() => {
      if (sessionWorkStore.get().readAt >= since) { off(); onNews(); }
    });
    sessionWorkStore.want(since);
    chatService.getStreamingState().catch(() => {});   // recorded by the service; the reconcile loop asks again
    return () => { upSinceRef.current = null; off(); };
  }, [up]);

  // A Hive session's messages count from when they are first seen here (`watched`), and a new
  // message alone changes no state.
  const hiveTabs = supported ? Object.keys(states).filter(isHiveTab).join('\n') : '';
  useEffect(() => {
    const offs = (hiveTabs ? hiveTabs.split('\n') : []).map((id) => {
      const store = messageStoreRegistry.getOrCreate(id);
      const newest = () => lastPersonMessage(store.getSnapshot())?.key;
      let seen = newest();
      return store.subscribe(() => { const key = newest(); if (key !== seen) { seen = key; onNews(); } });
    });
    return () => offs.forEach((off) => off());
  }, [hiveTabs]);

  useEffect(() => {
    const since = upSinceRef.current;
    const live = since !== null && sessionWorkStore.get().readAt >= since ? since : null;
    notifierRef.current?.update(Object.values(states).map(watched), live);
  }, [states, up, news]);
}
