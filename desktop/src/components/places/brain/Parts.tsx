/**
 * Parts — what a Brain is made of, in words: its six parts. A part that is one document opens
 * it beside the page; one that holds several lists them. A part may be empty and the Brain
 * complete without it.
 *
 * `partFiles` is those documents in the order they are listed.
 *
 * @exports Parts, partFiles
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { BrainDetail, BrainSection, SectionKey } from '../../../services/ddd';
import { FileRow } from '../kit';
import type { PageFile } from '../pageFiles';
import { useOpenDoc } from './brainPageApi';
import { agoText } from './when';

/** In the order a person asks: what it is, knows, may not do, can do, delivers, how it stays true. */
const ORDER: SectionKey[] = ['identity', 'knowledge', 'gates', 'capabilities', 'delivery', 'refresher'];
/** What each document is read for. */
const DOC_KEY: Record<string, string> = {
  'AGENTS.md': 'ui.BrainPage.doc_agents', 'PRODUCT.md': 'ui.BrainPage.doc_product', 'TECH.md': 'ui.BrainPage.doc_tech',
  'IMPROVEMENT.md': 'ui.BrainPage.doc_improvement', 'PROJECT.md': 'ui.BrainPage.doc_project', 'REFRESHER.md': 'ui.BrainPage.doc_refresher',
  'bindings.yaml': 'ui.BrainPage.doc_bindings', 'project-agent.yaml': 'ui.BrainPage.doc_projectAgent',
};

interface Member { path: string; file: string; title: string; name: string; ago?: string }

/** The file a member opens: a skill is a folder, read by its SKILL.md; another folder opens nothing. */
function memberOf(brain: string, m: BrainSection['members'][number], t: TFunction): Member {
  const name = m.path.split('/').pop() ?? m.path;
  const file = /\.[a-z0-9]+$/i.test(name) ? m.path : name.startsWith('s_') ? `${m.path}/SKILL.md` : '';
  return { path: m.path, file: file && `Projects/${brain}/${file}`, name, title: DOC_KEY[name] ? t(DOC_KEY[name]) : name.replace(/^s_/, ''), ago: m.mtime };
}

const membersOf = (detail: BrainDetail, key: SectionKey, t: TFunction) =>
  (detail.sections.find((s) => s.key === key)?.members ?? []).map((m) => memberOf(detail.name, m, t));

export const partFiles = (detail: BrainDetail | null, t: TFunction): PageFile[] => (detail
  ? ORDER.flatMap((k) => membersOf(detail, k, t)).filter((m) => m.file).map((m) => ({ path: m.file, title: m.title })) : []);

export function Parts({ detail, weekByDoc }: { detail: BrainDetail; weekByDoc: Record<string, number> }) {
  const { t } = useTranslation();
  const doc = useOpenDoc();
  // what it knows is what is looked for most: open from the start
  const [unfolded, setUnfolded] = useState<ReadonlySet<SectionKey>>(new Set(['knowledge']));
  const flip = (k: SectionKey) => setUnfolded((was) => { const n = new Set(was); if (!n.delete(k)) n.add(k); return n; });

  const line = (k: SectionKey, n: number): string => {
    if (n === 0) return t(k === 'gates' || k === 'capabilities' || k === 'delivery' ? 'ui.BrainPage.partNone' : 'ui.BrainPage.partMissing');
    if (k === 'gates') return t('ui.BrainPage.partGates', { count: n });
    if (k === 'capabilities') return t('ui.BrainPage.partSkills', { count: n });
    if (k === 'knowledge') return t('ui.BrainPage.partDocs', { count: n });
    return t(k === 'identity' ? 'ui.BrainPage.partIdentity' : k === 'delivery' ? 'ui.BrainPage.partDelivery' : 'ui.BrainPage.partRefresher');
  };

  return (
    <div data-testid="brain-parts">
      {ORDER.map((k) => {
        const members = membersOf(detail, k, t);
        const one = members.length === 1 && members[0].file ? members[0] : null;
        const open = !one && members.length > 0 && unfolded.has(k);
        const text = <><b>{t(`ui.BrainPage.part_${k}`)}</b><small>{line(k, members.length)}</small></>;
        return (
          <div key={k} tabIndex={members.length ? undefined : -1} data-testid={`part-${k}`}>
            {members.length === 0 ? <div className="br-part">{text}</div> : (
              <button type="button" className="br-part text-left" data-row data-open={(one && doc.path === one.file) || undefined} aria-expanded={one ? undefined : open} aria-pressed={one ? doc.path === one.file : undefined}
                onClick={() => (one ? doc.open(one.file, one.title) : flip(k))} data-testid={`part-open-${k}`}>{text}</button>
            )}
            {open && (
              <div className="br-members">
                {members.map((m) => {
                  const week = k === 'knowledge' ? weekByDoc[m.name] ?? 0 : 0;
                  const ago = agoText(m.ago, t);
                  const side = (week > 0 || ago) && <>{week > 0 && <span className="br-week-n">{t('ui.BrainPage.fromThisWeek', { n: week.toLocaleString() })}{ago && ' · '}</span>}{ago}</>;
                  return m.file ? <FileRow key={m.path} title={m.title} hint={m.path} side={side} open={doc.path === m.file} onOpen={() => doc.open(m.file, m.title)} testid={`part-file-${m.name}`} />
                    : <p key={m.path} className="pl-quiet br-folder">{m.name}</p>;
                })}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
