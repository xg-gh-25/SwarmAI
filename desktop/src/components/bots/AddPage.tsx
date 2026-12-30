/** AddPage — a new Bot (one built in chat, or a shipped template as a draft) and a new channel:
 *  a work channel brings the Inbox, GitHub and the feeds bring their own Bots. Between them the
 *  cards of the Bot plugins (./botPlugin), each with a form of its own. `without`: the Bots that
 *  did not start, of which nothing is loaded; no card before that is known. */
import { useTranslation } from 'react-i18next';
import { AddChannel } from '../inbox/AddChannel';
import { BotTemplatesPane } from '../layout/BotDrafts';
import { ReviewSourcesGroup } from '../layout/BotReviewSources';
import type { DispatchPrompt } from '../layout/overlayRegistry';
import { PLUGINS } from './botPlugin';
import { PageHead, useBots } from './kit';
import { PluginPart } from './PluginPart';

export function AddPage({ onAdded, onDispatch, close, without }: {
  onAdded: (id: string) => void; onDispatch?: DispatchPrompt; close: () => void; without?: string[];
}) {
  const { t } = useTranslation();
  const { notify } = useBots();
  return (
    <div data-testid="bots-add">
      <PageHead title={t('ui.Bots.addTitle')} sub={t('ui.Bots.addSub')} />
      <BotTemplatesPane onAdded={onAdded} onDispatch={onDispatch} close={close} />
      {without && PLUGINS.filter((p) => !p.ids.some((id) => without.includes(id))).map((p) => (
        <PluginPart key={p.ids[0]} of={p.ids[0]} loading={null}><p.AddCard onAdded={onAdded} /></PluginPart>
      ))}
      <AddChannel notify={notify} />
      <ReviewSourcesGroup />
    </div>
  );
}
