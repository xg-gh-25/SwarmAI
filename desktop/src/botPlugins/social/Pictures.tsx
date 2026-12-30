/**
 * Pictures: the pages of a post, one large and all of them below, or its film; one page fills the window
 * when it is pressed.
 *
 * @exports Pictures
 */
import { useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { Act, Icon } from '../../components/look';
import { useDialogLayer } from '../../hooks/useLayer';
import { useChannel } from './api';
import { filmUrl, pictureUrl, type Note, type NoteRow } from './routes';

/** The pages of a note, one large and all of them below; a film plays in place. */
export function Pictures({ note }: { note: NoteRow | Note }) {
  const { t } = useTranslation();
  const { platform } = useChannel();
  const [at, setAt] = useState(1);
  const [broken, setBroken] = useState<ReadonlySet<string>>(new Set());
  const [large, setLarge] = useState(false);
  if (note.kind === 'film') {
    return <div className="pb-pics" data-hue={4}><video className="pb-page" controls preload="metadata" poster={pictureUrl(platform, note, 1)} src={filmUrl(platform, note)} aria-label={note.title} data-testid="publish-film" /></div>;
  }
  const n = note.pages ?? 0;
  const now = Math.min(at, n);
  if (!n) return <div className="pb-pics" data-hue={4}><div className="pb-page pb-none"><Icon n="image" size="md" /><span>{t(note.state === 'rejected' ? 'ui.Social.noPagesBack' : 'ui.Social.noPages')}</span></div></div>;
  const src = pictureUrl(platform, note, now);
  const go = (to: number) => setAt(Math.min(n, Math.max(1, to)));
  return (
    <div className="pb-pics" data-hue={4} data-testid="publish-pages" onKeyDown={(e) => {
      const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
      if (step) { e.preventDefault(); go(now + step); }
    }}>
      <div className="pb-stage">
      {broken.has(src) ? <div className="pb-page pb-none"><Icon n="broken_image" size="md" /><span>{t('ui.Social.pageUnread', { n: now })}</span></div>
        : (
          <button type="button" className="pb-open" aria-label={t('ui.Social.enlarge')} title={t('ui.Social.enlarge')} onClick={() => setLarge(true)} data-testid="publish-enlarge">
            <img className="pb-page" src={src} alt={t('ui.Social.pageOf', { n: now, of: n })} data-testid="publish-page" onError={() => setBroken((b) => new Set([...b, src]))} />
            <span className="pb-zoom"><Icon n="zoom_in" /></span>
          </button>
        )}
        {n > 1 && <>
          <button type="button" className="pb-turn text-left" data-to="previous" aria-disabled={now === 1} aria-label={t('ui.Social.previous')} title={t('ui.Social.previous')} onClick={() => go(now - 1)} data-testid="publish-previous"><Icon n="chevron_left" size="md" /></button>
          <button type="button" className="pb-turn text-left" data-to="next" aria-disabled={now === n} aria-label={t('ui.Social.next')} title={t('ui.Social.next')} onClick={() => go(now + 1)} data-testid="publish-next"><Icon n="chevron_right" size="md" /></button>
        </>}
      </div>
      <div className="pb-thumbs">
        {Array.from({ length: n }, (_, i) => i + 1).map((i) => (
          <button key={i} type="button" className="pb-thumb" aria-current={i === now || undefined} aria-label={t('ui.Social.pageOf', { n: i, of: n })} onClick={() => go(i)}>
            <img src={pictureUrl(platform, note, i)} alt="" loading="lazy" decoding="async" />
          </button>
        ))}
      </div>
      {large && <Large src={src} n={now} of={n} go={go} onClose={() => setLarge(false)} />}
    </div>
  );
}

/** One page as large as the window: its small words are to be proofread. */
function Large({ src, n, of, go, onClose }: { src: string; n: number; of: number; go: (to: number) => void; onClose: () => void }) {
  const { t } = useTranslation();
  const box = useRef<HTMLDivElement>(null);
  useDialogLayer(true, box, onClose);
  // outside the page: its scroll area would keep a fixed box inside itself
  return createPortal(
    <div ref={box} className="pb-large" role="dialog" aria-modal tabIndex={-1} aria-label={t('ui.Social.pageOf', { n, of })} data-testid="publish-large" onClick={onClose}>
      <img src={src} alt="" />
      <div className="lk-acts" onClick={(e) => e.stopPropagation()}>
        <Act icon="chevron_left" disabled={n === 1} aria-label={t('ui.Social.previous')} onClick={() => go(n - 1)} />
        <span>{n}/{of}</span>
        <Act icon="chevron_right" disabled={n === of} aria-label={t('ui.Social.next')} onClick={() => go(n + 1)} data-testid="publish-large-next" />
        <Act icon="close" aria-label={t('ui.Social.close')} onClick={onClose} data-testid="publish-large-close" />
      </div>
    </div>, document.body);
}
