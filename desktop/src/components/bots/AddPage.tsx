/** AddPage — a new Bot (one built in chat, or a shipped template as a draft) and a new channel:
 *  a work channel brings the Inbox, GitHub and the feeds bring their own Bots. Between them the
 *  Bots that publish, each set up with a form of its own (./publish/SetUp). */
import { lazy, Suspense } from 'react';
import { useTranslation } from 'react-i18next';
import { AddChannel } from '../inbox/AddChannel';
import { BotTemplatesPane } from '../layout/BotDrafts';
import { ReviewSourcesGroup } from '../layout/BotReviewSources';
import type { DispatchPrompt } from '../layout/overlayRegistry';
import { PageHead, useBots } from './kit';

const PublisherCards = lazy(() => import('./publish/SetUp').then((m) => ({ default: m.PublisherCards })));

export function AddPage({ onAdded, onDispatch, close }: { onAdded: (id: string) => void; onDispatch?: DispatchPrompt; close: () => void }) {
  const { t } = useTranslation();
  const { notify } = useBots();
  return (
    <div data-testid="bots-add">
      <PageHead title={t('ui.Bots.addTitle')} sub={t('ui.Bots.addSub')} />
      <BotTemplatesPane onAdded={onAdded} onDispatch={onDispatch} close={close} />
      <Suspense fallback={null}><PublisherCards onAdded={onAdded} /></Suspense>
      <AddChannel notify={notify} />
      <ReviewSourcesGroup />
    </div>
  );
}
