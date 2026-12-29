/**
 * SeesFiles — the context files every chat gets, one row each: the file, how it is loaded and
 * how big it is here; under it what is in every chat too and is no file
 * (docs/design/2026-12-29-what-swarm-sees.md).
 *
 * How a file is loaded is what the backend recorded when it put it in (`facts.load`), never
 * worked out from the file's name: a Hive with an older SwarmAI does not say, and the row is
 * then without it.
 *
 * @exports SeesFiles
 */
import { useTranslation } from 'react-i18next';
import type { PartGroup, PromptPart } from '../../types';
import { Chevron, Go, Icon } from '../look';
import type { ReadAt } from './SeesReader';
import { GROUPS, listTotalOf, loadOf, nameOf, partSizeOf } from './seesData';

/** The groups that stand in every chat, and what their way to the Brain is called. */
const TO_BRAIN: Partial<Record<PartGroup, string>> = { you: 'ui.WhatSwarmSees.changeAll', learned: 'ui.WhatSwarmSees.seeAll' };

export function SeesFiles({ parts, onRead, onBrain }: { parts: PromptPart[]; onRead: (at: ReadAt) => void; onBrain: () => void }) {
  const { t } = useTranslation();
  const every = parts.filter((p) => p.group !== 'chat');
  const files = every.filter((p) => p.file);
  const given = files.filter((p) => !p.missing);
  const lost = files.length - given.length;
  const beside = every.filter((p) => !p.file && !p.missing);
  return (
    <section>
      <div className="sw-files-head">
        <h3 className="sw-title">{t('ui.WhatSwarmSees.files')}</h3>
        <span data-testid="sees-files-total">{t('ui.WhatSwarmSees.filesTotal', { count: given.length, size: listTotalOf(given) })}</span>
        {lost > 0 && <span data-missing>{t('ui.WhatSwarmSees.filesLost', { count: lost })}</span>}
      </div>
      <div className="sw-files" data-testid="sees-files">
        <div className="sw-cols" aria-hidden="true">
          <span>{t('ui.WhatSwarmSees.colFile')}</span><span>{given.some((p) => loadOf(p, t)) && t('ui.WhatSwarmSees.colLoad')}</span><span>{t('ui.WhatSwarmSees.colSize')}</span>
        </div>
        {GROUPS.map((g) => ({ ...g, files: files.filter((p) => p.group === g.key), name: t(`ui.WhatSwarmSees.group_${g.key}`) })).filter((g) => g.files.length).map((g) => (
          <div key={g.key} className="sw-group" data-hue={g.hue} data-sees-group={g.key} tabIndex={-1} role="group" aria-label={g.name} data-testid={`sees-group-${g.key}`}>
            <div className="sw-group-head"><span className="lk-mark"><Icon n={g.icon} /></span><h4>{g.name}</h4>
              {TO_BRAIN[g.key] && <Go onClick={onBrain}>{t(TO_BRAIN[g.key]!)}</Go>}</div>
            {g.files.map((p) => <FileRow key={p.id} part={p} onRead={onRead} />)}
          </div>
        ))}
      </div>
      {beside.map((p) => (
        <button key={p.id} type="button" className="sw-beside text-left" onClick={() => onRead({ part: p.id })} data-testid={`sees-part-${p.id}`}>
          <span>{t('ui.WhatSwarmSees.besideFiles')}</span> <b>{nameOf(p, t)}</b><em>{t('ui.WhatSwarmSees.tokens', { size: partSizeOf(p, t) })}</em><Chevron />
        </button>
      ))}
    </section>
  );
}

function FileRow({ part, onRead }: { part: PromptPart; onRead: (at: ReadAt) => void }) {
  const { t } = useTranslation();
  const name = nameOf(part, t), load = loadOf(part, t), size = partSizeOf(part, t);
  const file = <span className="sw-name"><code>{part.file}</code>{name !== part.file && <span>{name}</span>}</span>;
  if (part.missing) {
    return <div className="sw-row" data-missing data-testid={`sees-part-${part.id}`}>{file}<span className="sw-load">{t('ui.WhatSwarmSees.notIn')}</span></div>;
  }
  return (
    <button type="button" className="sw-row text-left" onClick={() => onRead({ part: part.id })} data-testid={`sees-part-${part.id}`}
      aria-label={[part.file, name !== part.file && name, load, t('ui.WhatSwarmSees.tokens', { size })].filter(Boolean).join(t('ui.WhatSwarmSees.listJoin'))}>
      {file}<span className="sw-load">{load}</span><em>{size}</em><Chevron />
    </button>
  );
}
