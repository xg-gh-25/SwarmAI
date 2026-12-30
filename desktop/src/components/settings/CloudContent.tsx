/**
 * CloudContent (Settings, Who may do what) — the person's switch "EC2 Hives and Elastic Workers
 * take only public content" (PUT /hive/cloud-public-only, backend core/content_level). A refusal
 * shows the route's own text and the switch stays.
 *
 * @exports CloudContent
 */
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { hiveService } from '../../services/hive';
import { Switch } from '../look';
import { Row, useSave } from './kit';

export function CloudContent({ on, reload }: { on: boolean; reload: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { save, run } = useSave();
  // a Brain's page says where its content goes, which this changes
  const saved = () => { void qc.invalidateQueries({ queryKey: ['brain-detail'] }); reload(); };
  return (
    <Row testid="human-cloud-public-only" title={t('settings.human.cloud.title')} note={t(on ? 'settings.human.cloud.on' : 'settings.human.cloud.off')} save={save}>
      <Switch on={on} aria-label={t('settings.human.cloud.title')} disabled={save.kind === 'saving'} data-testid="human-cloud-switch"
        onClick={() => { void run(() => hiveService.setCloudPublicOnly(!on)).then((ok) => { if (ok) saved(); }); }} />
    </Row>
  );
}
