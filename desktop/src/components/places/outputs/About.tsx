/**
 * About — the line under an opened file's name: for a Pollinate work what it is, unfolding to
 * what else it holds (WorkPanel); for an outcome with no known chat, the way to ask for a
 * change. An outcome with neither has no line.
 *
 * @exports About
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMaker } from './chat';
import type { Made } from './model';
import { WorkPanel } from './WorkPanel';
import { amount, kindWord, stageOf, versionOf } from './words';

export function About({ o, onFile, onChat }: { o: Made; onFile: (path: string) => void; onChat: () => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const { name, asking } = useMaker(o);
  if (!o.work && (name || asking)) return null;
  return (
    <div className="ou-about" data-testid="outputs-about">
      <div className="ou-about-line">
        {o.work && (
          <button type="button" className="ou-about-more" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="outputs-about-more">
            <span className="material-symbols-outlined icon-sm" aria-hidden>{open ? 'expand_less' : 'expand_more'}</span>
            <span>{[kindWord(o, t), amount(o, t), versionOf(o.work, t), stageOf(o.work, t)].filter(Boolean).join(' · ')}</span>
          </button>
        )}
        {!name && !asking && <button type="button" className="btn-sm btn-ghost" onClick={onChat} data-testid="outputs-about-chat">{t('ui.Outputs.inChat')}</button>}
      </div>
      {open && o.work && <WorkPanel work={o.work} onFile={onFile} />}
    </div>
  );
}
