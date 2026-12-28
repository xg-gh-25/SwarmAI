/**
 * Distribution — taking a Brain out. Publishing is on demand: the person names the destination
 * in the chat each time (s_ddd-distribute asks for it), nothing about it is declared in the
 * Brain. So this shows one fact, whether the last package is still what the Brain knows, and
 * starts it in a chat; with no chat to take it, the message is copied. `aim.json` is what a
 * package says about the Brain.
 *
 * @exports Distribution
 */
import { Trans, useTranslation } from 'react-i18next';
import { useDistribution } from '../../../services/ddd';
import { copyToClipboard } from '../../../utils/clipboard';
import { Act } from '../../look';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { say, useBrainPage, useOpenDoc } from './brainPageApi';
import { errorText } from './betterParts';
import { Fold } from './Fold';

/** Where each kind of package goes (label: an i18n key; how it is installed: a command). */
const TARGETS = {
  'aim-capabilities': { labelKey: 'ui.BrainPage.targetInternal', install: 'CR → aim plugins install' },
  'open-plugin': { labelKey: 'ui.BrainPage.targetExternal', install: 'git push → install.sh' },
};

export function Distribution({ name }: { name: string }) {
  const { t } = useTranslation();
  const { toChat } = useBrainPage();
  const doc = useOpenDoc();
  const { data, error, refetch } = useDistribution(name);
  if (!data) {
    return error ? <OverlayError compact testid="distribute-error" message={t('ui.BrainPage.distributionLoadFailed', { error: errorText(error) })} onRetry={() => { void refetch(); }} />
      : <OverlayLoading label={t('ui.BrainPage.loadingDistribution')} />;
  }
  const command = `distribute this ddd: ${name}`;
  const start = () => {
    if (toChat(command, false)) return;
    void copyToClipboard(command).then((ok) => say(t(ok ? 'ui.BrainPage.copiedPaste' : 'ui.BrainPage.copyFailed'), ok ? 'info' : 'warning'));
  };
  // three answers, never two: an output that is not in git cannot be compared
  const fresh = !data.has_output ? 'ui.BrainPage.neverDistributed' : data.source_changed_since === true ? 'ui.BrainPage.sourceChanged'
    : data.source_changed_since === false ? 'ui.BrainPage.upToDate' : 'ui.BrainPage.freshnessUnknown';
  return (
    <div className="br-pad" data-testid="brainhub-distribute">
      <p className="text-body" data-tone={data.source_changed_since ? 'soon' : undefined} data-testid="distribute-freshness">{t(fresh)}</p>
      {data.has_output && <p className="pl-quiet">{t('ui.BrainPage.lastOutput', { path: data.output_path ?? '', day: data.last_distribute_time?.slice(0, 10) ?? '' })}</p>}
      <div className="lk-acts br-acts">
        <Act main icon="forum" onClick={start} title={t('ui.BrainPage.sendDistributeTitle')} data-testid="distribute-button">{t('ui.BrainPage.distributeThis')}</Act>
        <Act icon="edit" aria-pressed={doc.path === `Projects/${name}/aim.json`} onClick={() => doc.open(`Projects/${name}/aim.json`)} data-testid="brain-aim">{t('ui.BrainPage.editAimJson')}</Act>
      </div>
      <Fold icon="help" hue={5} title={t('ui.BrainPage.howItWorks')} testid="distribute-guideline">{() => <div className="br-how">
        <p>{t('ui.BrainPage.flowBody')}</p>
        <p><Trans i18nKey="ui.BrainPage.emitNotPublish" components={{ strong: <b /> }} /></p>
        <h5 className="br-h">{t('ui.BrainPage.targetLegendTitle')}</h5>
        <ul>
          {Object.entries(TARGETS).map(([target, { labelKey, install }]) => (
            <li key={target}><b>{t(labelKey)}</b>: <code>{target}</code>, <code>{install}</code></li>
          ))}
          <li data-testid="distribute-cloud-unsupported"><Trans i18nKey="ui.BrainPage.cloudUnsupported" components={{ b: <b /> }} /></li>
        </ul>
      </div>}</Fold>
    </div>
  );
}
