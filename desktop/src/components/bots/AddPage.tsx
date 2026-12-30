/** AddPage — a new Bot (one built in chat, or a shipped template as a draft) and a new channel:
 *  a channel brings the Bot that owns it. Between them the cards of the Bot plugins (./botPlugin),
 *  each with a form of its own; after them what else a Bot reads from. `without`: the plugins that
 *  did not start, of which nothing is loaded; nothing of any before that is known. */
import { useTranslation } from 'react-i18next';
import { AddChannel } from '../inbox/AddChannel';
import { BotTemplatesPane } from '../layout/BotDrafts';
import type { DispatchPrompt } from '../layout/overlayRegistry';
import { plugins, type BotPlugin } from './botPlugin';
import { PageHead, useBots } from './kit';
import { PluginPart } from './PluginPart';

export function AddPage({ onAdded, onDispatch, close, without }: {
  onAdded: (id: string) => void; onDispatch?: DispatchPrompt; close: () => void; without?: Array<BotPlugin | undefined>;
}) {
  const { t } = useTranslation();
  const { notify } = useBots();
  const loaded = without ? plugins().filter((p) => !without.includes(p)) : [];
  return (
    <div data-testid="bots-add">
      <PageHead title={t('ui.Bots.addTitle')} sub={t('ui.Bots.addSub')} />
      <BotTemplatesPane onAdded={onAdded} onDispatch={onDispatch} close={close} />
      {loaded.map(({ AddCard }, i) => AddCard && <PluginPart key={i} of="card" loading={null}><AddCard onAdded={onAdded} /></PluginPart>)}
      <AddChannel notify={notify} />
      {loaded.map(({ AddSource }, i) => AddSource && <PluginPart key={i} of="source" loading={null}><AddSource /></PluginPart>)}
    </div>
  );
}
