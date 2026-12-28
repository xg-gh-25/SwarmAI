/**
 * Unfolded — under the card of a Pollinate work that has nothing to open beside the page: what
 * it holds so far (WorkPanel), and the way to its chat, which is looked for only while this is
 * unfolded. A work kept outside the workspace says so: its files cannot be shown here.
 *
 * @exports Unfolded
 */
import { useTranslation } from 'react-i18next';
import { Act } from '../../look';
import { useMaker } from './chat';
import type { Made } from './model';
import { WorkPanel } from './WorkPanel';

export function Unfolded({ o, onPart, onChat, going }: { o: Made; onPart: (o: Made, path: string) => void; onChat: (o: Made) => void; going: boolean }) {
  const { t } = useTranslation();
  const { name, asking } = useMaker(o);
  if (!o.work) return null;
  return (
    <div className="ou-unfold" data-testid="outputs-unfolded">
      {!o.work.inWorkspace && <p className="pl-quiet" data-testid="outputs-outside">{t('ui.Outputs.outside', { path: o.work.path })}</p>}
      <WorkPanel work={o.work} onFile={(p) => onPart(o, p)} />
      <div className="ou-unfold-foot">
        {name && <span className="pl-quiet">{t('ui.Outputs.fromChat', { name })}</span>}
        <Act small icon={name || asking ? 'forum' : 'edit'} disabled={going} onClick={() => onChat(o)} data-testid="outputs-unfolded-chat">
          {t(name || asking ? 'ui.Outputs.toChat' : 'ui.Outputs.inChat')}</Act>
      </div>
    </div>
  );
}
