/**
 * Parts — what a Brain is made of, in words: its six parts, each with its own mark. A part opens
 * in place and lists its documents and skills, and each of those opens beside the page. A part
 * may be empty and the Brain complete without it.
 *
 * `partFiles` is those documents in the order they are listed.
 *
 * @exports Parts, partFiles
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { BrainDetail, BrainSection, SectionKey } from '../../../services/ddd';
import { Icon, Open, type Hue } from '../../look';
import { FileRow } from '../kit';
import type { PageFile } from '../pageFiles';
import { useOpenDoc } from './brainPageApi';
import { agoText } from './when';

/** In the order a person asks: what it is, knows, may not do, can do, delivers, how it stays true. */
const ORDER: SectionKey[] = ['identity', 'knowledge', 'gates', 'capabilities', 'delivery', 'refresher'];
const LOOK: Record<SectionKey, { icon: string; hue: Hue }> = {
  identity: { icon: 'badge', hue: 5 }, knowledge: { icon: 'menu_book', hue: 0 }, gates: { icon: 'shield', hue: 'error' },
  capabilities: { icon: 'bolt', hue: 2 }, delivery: { icon: 'local_shipping', hue: 3 }, refresher: { icon: 'autorenew', hue: 1 },
};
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
    <div className="lk-card"><div className="lk-rows" data-testid="brain-parts">
      {ORDER.map((k) => {
        const members = membersOf(detail, k, t);
        const { icon, hue } = LOOK[k];
        const row = <><span className="lk-mark" data-hue={hue}><Icon n={icon} size="xs" /></span><span className="lk-say"><b>{t(`ui.BrainPage.part_${k}`)}</b><small>{line(k, members.length)}</small></span></>;
        // nothing in it: said, and gone to from the map, but it opens nothing
        if (!members.length) return <div key={k} tabIndex={-1} className="lk-row" data-testid={`part-${k}`}>{row}</div>;
        return (
          <Open key={k} open={unfolded.has(k)} onToggle={() => flip(k)} row={row} data-testid={`part-${k}`} buttonTestid={`part-open-${k}`}>
            <div className="br-members">
              {members.map((m) => {
                const week = k === 'knowledge' ? weekByDoc[m.name] ?? 0 : 0;
                const ago = agoText(m.ago, t);
                const side = (week > 0 || ago) && <>{week > 0 && <span className="br-week-n">{t('ui.BrainPage.fromThisWeek', { n: week.toLocaleString() })}{ago && ' · '}</span>}{ago}</>;
                return m.file ? <FileRow key={m.path} hue={hue} title={m.title} hint={m.path} side={side} open={doc.path === m.file} onOpen={() => doc.open(m.file, m.title)} testid={`part-file-${m.name}`} />
                  : <p key={m.path} className="pl-quiet br-folder">{m.name}</p>;
              })}
            </div>
          </Open>
        );
      })}
    </div></div>
  );
}
