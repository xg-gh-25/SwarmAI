/**
 * The files a run brought back, a row each: its type, its name, its folder. One placed on this
 * machine opens in the Canvas, and its path can be copied; one left on the Hive says why. The
 * first few are listed, the rest once asked for: a run can bring back hundreds of pictures, and
 * what changed comes after them.
 *
 * @exports RunFiles
 */
import { useContext, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { FileTypeIcon } from '../../common/FileTypeIcon';
import { Act, Chevron, Go } from '../../look';
import { shortFolder } from '../../../pages/chat/components/ItemRows';
import { ReadOnlyContext } from '../../../pages/chat/readOnlyContext';
import type { SwarmOutResult } from '../../../services/swarmOut';
import { baseName, dirOf } from '../changedFiles';
import { PopSection } from '../popParts';

const FIRST_FILES = 5;
type BackFile = SwarmOutResult['work']['files'][number];

export function RunFiles({ files }: { files: BackFile[] }) {
  const { t } = useTranslation();
  const [all, setAll] = useState(false);
  // the press takes its button away: the focus goes to the first file it brought
  const rows = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (all) [...(rows.current?.children ?? [])].slice(FIRST_FILES).flatMap((x) => [...x.querySelectorAll('button')])[0]?.focus({ preventScroll: true });
  }, [all]);
  const shown = all || files.length <= FIRST_FILES + 1 ? files : files.slice(0, FIRST_FILES);
  return (
    <PopSection icon="attach_file" hue={2} title={t('swarmOut.review.deliverables')} count={files.length} testId="swarm-out-review-files">
      <div className="lk-card">
        <div className="lk-rows" ref={rows}>
          {shown.map((f, i) => (f.local ? <Placed key={`${i}:${f.local}`} path={f.local} /> : <OnHive key={`${i}:${f.path ?? ''}`} f={f} />))}
        </div>
        {shown.length < files.length && (
          <p className="rp-more" data-in="card"><Go down onClick={() => setAll(true)} data-testid="swarm-out-review-files-more">{t('swarmOut.detail.moreFiles', { count: files.length - shown.length })}</Go></p>
        )}
      </div>
    </PopSection>
  );
}

/** The name's button covers the row, so the row opens the file and the copy beside the chevron
 *  is a button of its own. */
function Placed({ path }: { path: string }) {
  const { t } = useTranslation();
  const readOnly = useContext(ReadOnlyContext);
  const [copied, setCopied] = useState(false);
  const name = baseName(path);
  const what = <><span>{name}</span><small className="lk-cut">{shortFolder(dirOf(path) || '/')}</small></>;
  const open = () => document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path } }));
  const copy = async () => {
    const { copyToClipboard } = await import('../../../utils/clipboard');
    if (!await copyToClipboard(path)) return;
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  const label = t(copied ? 'chat.turn.deliverables.copied' : 'chat.turn.deliverables.copyPath');
  return (
    <div className="lk-row rp-file" data-opens={!readOnly || undefined} data-path={path} title={path} data-testid="swarm-out-review-file">
      <FileTypeIcon name={name} size="md" />
      {readOnly ? <span className="lk-say">{what}</span> : (
        <>
          <button type="button" className="lk-say text-left" onClick={open}>{what}</button>
          <Act small icon={copied ? 'check' : 'content_copy'} aria-label={label} title={label} onClick={() => { void copy(); }} />
          <Chevron />
        </>
      )}
    </div>
  );
}

function OnHive({ f }: { f: BackFile }) {
  const { t } = useTranslation();
  const path = f.path ?? '';
  const why = f.not_placed ? t('swarmOut.review.notPlaced')
    : f.not_sealed ? t(`swarmOut.review.notSealed.${f.not_sealed}`, { defaultValue: t('swarmOut.review.notSealed.other') }) : t('swarmOut.review.onHive');
  return (
    <div className="lk-row" data-path={path} title={path} data-testid="swarm-out-review-file-hive">
      <FileTypeIcon name={baseName(path)} size="md" muted />
      <span className="lk-say"><span className="lk-cut">{baseName(path)}</span>
        <small data-testid={f.not_placed ? 'swarm-out-review-file-not-placed' : f.not_sealed ? 'swarm-out-review-file-not-sealed' : undefined}>{why}</small></span>
    </div>
  );
}
