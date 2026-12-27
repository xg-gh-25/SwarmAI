/**
 * chat — the chat an outcome was made in, and the way to it.
 *
 * A Pollinate work names its chat. For any other outcome it is a guess made from mentions
 * (GET /artifacts/session), right most of the time and unknown for about a third, so it is
 * asked for the large and the open outcome only, never for every card. Unknown shows nothing;
 * going to it then writes the request in a chat, not sent, for the person to finish.
 *
 * @exports useMaker, useGoToChat, Maker
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useShortTitles } from '../../../pages/chat/shortTitle';
import { continueInSession } from '../../layout/continueInSession';
import { outputNames } from '../../layout/outcomes';
import { overlayQuery } from '../../layout/overlayQueries';
import type { Made } from './model';
import type { T } from './words';

function chatQuery(o: Made) {
  const w = o.work;
  return overlayQuery.outputChat(w?.open?.session ?? w?.versions[w.versions.length - 1]?.session ?? w?.session ?? null, outputNames(w ? { ...o, key: w.path } : o));
}

export interface Maker {
  /** what its tab is called; null: no chat is known for it */
  name: string | null;
  /** the answer is still being looked for */
  asking: boolean;
}

export function useMaker(o: Made | null | undefined): Maker {
  const q = useQuery({ ...(o ? chatQuery(o) : overlayQuery.outputChat(null, [])), enabled: !!o });
  const chat = o ? q.data : null;
  const short = useShortTitles(chat ? [chat.id] : []);
  return { name: chat ? short[chat.id] || chat.title || null : null, asking: !!o && q.isPending };
}

const toast = (message: string) => document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message, severity: 'warning', id: 'outputs-chat' } }));

/** What a request in a chat begins with. `file`: the one on screen, named when it is not what
 *  the outcome opens by itself. */
function request(o: Made, file: string | undefined, t: T): string {
  if (!o.work) return t('ui.Outputs.changePrompt', { path: file ?? o.main.path });
  const what = { kind: t(`ui.Outputs.work_${o.work.kind}`, { defaultValue: o.work.kind }), path: o.work.path, title: o.title };
  return file && file !== o.opens ? t('ui.Outputs.continueAtPrompt', { ...what, file: file.replace(`${o.work.path}/`, '') }) : t('ui.Outputs.continuePrompt', what);
}

/** To the chat an outcome was made in; the page closes once a tab took it. One click is one
 *  request: `going` while the chat is looked for. */
export function useGoToChat({ close, onDispatch, resumeSession }: {
  close: () => void; onDispatch: (prompt: string) => boolean; resumeSession?: (session: unknown) => boolean;
}): { goToChat: (o: Made, file?: string) => void; going: boolean } {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [going, setGoing] = useState(false);
  const busy = useRef(false);
  const here = useRef(true);
  useEffect(() => { here.current = true; return () => { here.current = false; }; }, []);
  const latest = useRef({ close, onDispatch, resumeSession });
  latest.current = { close, onDispatch, resumeSession };
  const goToChat = useCallback(async (o: Made, file?: string) => {
    if (busy.current) return;
    busy.current = true;
    setGoing(true);
    try {
      const chat = await qc.fetchQuery(chatQuery(o)).catch(() => null);
      if (!here.current) return;        // the person went on: nothing is opened or closed for them
      const to = latest.current;
      const landed = (chat && await continueInSession(chat.id, '', to.resumeSession)) || to.onDispatch(request(o, file, t));
      if (landed) to.close(); else toast(t('ui.Outputs.noChat'));
    } finally {
      busy.current = false;
      setGoing(false);
    }
  }, [qc, t]);
  return { goToChat, going };
}
