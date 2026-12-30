/**
 * Evidence: what a topic rests on, a piece a line: what it says, for what it holds, where it comes
 * from, and whether only this person could have it. A piece can be changed, taken out or added; the
 * posts written before keep their text and say that their evidence changed.
 *
 * @exports Evidence
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { OpenLink, useBots } from '../../components/bots/kit';
import { Act, Icon, Tag } from '../../components/look';
import { useHeld } from './edit';
import { refusalOf, refusal, sourceName } from './words';
import { useSocial } from './api';
import { BOT } from './queries';
import { social, type BlockKind, type Topic } from './routes';

const KINDS: BlockKind[] = ['number', 'story', 'steps', 'fact', 'quote', 'limit'];
/** A piece being typed: what it began from, and nothing of the store for a new one. */
interface Draft { kind: BlockKind; text: string; from: string | null }
/** The drafts by piece; a new one is under NEW. */
type Drafts = Record<string, Draft>;
const NEW = '';

export function Evidence({ topic: x }: { topic: Topic }) {
  const { t } = useTranslation();
  const { bot, run, busy } = useSocial();
  // each piece has a draft of its own: opening one, or taking one out, never takes the words of another
  const [held, hold, now] = useHeld<Drafts>(`${BOT}/evidence/${x.id}`);
  const [problem, setProblem] = useState('');
  const drafts = held ?? {};
  const { gone, putAway } = useBots();
  const blocks = (x.core?.blocks ?? []).filter((b) => !gone.has(`${x.id}/${b.id}`));
  const off = !!busy || !bot.here;
  const put = (id: string, d: Draft | null) => {
    const { [id]: _old, ...rest } = now() ?? {};
    const next = d ? { ...rest, [id]: d } : rest;
    hold(Object.keys(next).length ? next : null);
  };
  // it may be the person's own words: a way back first, then that one is taken out of what is there by then
  const out = (id: string) => putAway({ ids: [`${x.id}/${id}`], bot: BOT, said: t('ui.Social.evidenceIsOut'), write: async () => {
    const core = (await social.page()).topics.find((y) => y.id === x.id)?.core;
    if (core) await social.core(x.id, core.version, core.blocks.filter((b) => b.id !== id));
  } });
  const save = async (next: Parameters<typeof social.core>[2], id?: string) => {
    setProblem('');
    const sent = id === undefined ? undefined : drafts[id]?.text;
    let no = '';
    const ok = await run('core', async () => { try { await social.core(x.id, x.core?.version ?? 0, next); } catch (e) { no = refusalOf(e).code === 'edited' ? t('ui.Social.evidenceEdited') : refusal(e, t); throw e; } });
    if (!ok) { setProblem(no); return; }
    // what was typed while it was being saved stays
    if (id !== undefined && now()?.[id]?.text === sent) put(id, null);
  };
  const send = (id: string) => {
    const d = drafts[id];
    const text = d?.text.trim();
    if (!text) return;
    void save(blocks.some((b) => b.id === id) ? blocks.map((b) => (b.id === id ? { ...b, text, from: 'person' } : b)) : [...blocks, { kind: d.kind, text, holds_when: '', from: 'person' }], id);
  };
  const form = (id: string) => {
    const d = drafts[id];
    const stored = blocks.find((b) => b.id === id);
    return (
      <form className="so-again" onSubmit={(e) => { e.preventDefault(); send(id); }} data-testid="social-evidence-form" data-item-id={id || undefined}>
        {!stored && <div className="lk-seg" role="group" aria-label={t('ui.Social.kindOf')}>{KINDS.map((k) => <button key={k} type="button" aria-pressed={d.kind === k} onClick={() => put(id, { ...d, kind: k })}>{t(`ui.Social.kind_${k}`)}</button>)}</div>}
        {stored && d.from !== null && stored.text !== d.from && <p className="so-beside" data-testid="social-evidence-now">{t('ui.Social.evidenceNow', { text: stored.text })}</p>}
        <textarea className="pb-input" rows={2} value={d.text} aria-label={t('ui.Social.evidenceText')} placeholder={t('ui.Social.evidenceHint')} onChange={(e) => put(id, { ...d, text: e.target.value })} data-testid="social-evidence-text" />
        <div className="lk-acts"><Act small submit icon="save" disabled={off || !d.text.trim()} data-testid="social-evidence-save">{t('ui.Social.evidenceSave')}</Act><Act small icon="close" onClick={() => { put(id, null); setProblem(''); }}>{t('ui.Social.cancel')}</Act></div>
      </form>
    );
  };
  // one whose piece was taken out elsewhere is a new piece now
  const loose = Object.keys(drafts).filter((id) => !blocks.some((b) => b.id === id));
  return (
    <section className="so-evidence" data-testid="social-evidence">
      <h5>{t('ui.Social.evidence')}</h5>
      {blocks.length > 0 ? (
        <ul>
          {blocks.map((b) => (drafts[b.id] ? <li key={b.id}>{form(b.id)}</li> : (
            <li key={b.id} data-testid="social-piece" data-item-id={b.id}>
              <Tag>{t(`ui.Social.kind_${b.kind}`)}</Tag>
              <div className="min-w-0 flex-1"><p>{b.text}</p><small>{b.own && <span className="so-own"><Icon n="person" size="xs" />{t('ui.Social.own')}</span>}<From from={b.from} />{b.holds_when && <span>{t('ui.Social.holdsWhen', { when: b.holds_when })}</span>}</small></div>
              <div className="lk-acts">
                <Act small icon="edit" disabled={off} aria-label={t('ui.Social.evidenceChange')} title={t('ui.Social.evidenceChange')} onClick={() => put(b.id, { kind: b.kind, text: b.text, from: b.text })} data-testid="social-piece-edit" />
                <Act small icon="close" disabled={off} aria-label={t('ui.Social.evidenceOut')} title={t('ui.Social.evidenceOut')} onClick={() => out(b.id)} data-testid="social-piece-out" />
              </div>
            </li>
          )))}
        </ul>
      ) : <p className="bt-note" data-testid="social-no-evidence">{t(x.sources.length ? 'ui.Social.noEvidence' : 'ui.Social.noEvidenceAtAll')}</p>}
      {!x.core && x.sources.length > 0 && <ul className="so-from" aria-label={t('ui.Social.readFrom')}>{x.sources.map((s) => <li key={s}><From from={s} /></li>)}</ul>}
      {loose.map((id) => <div key={id}>{form(id)}</div>)}
      {!drafts[NEW] && <Act small icon="add" disabled={off} onClick={() => put(NEW, { kind: 'number', text: '', from: null })} data-testid="social-evidence-add">{t('ui.Social.evidenceAdd')}</Act>}
      {problem && <p className="bt-note" data-tone="error" role="alert" data-testid="social-evidence-problem">{problem}</p>}
    </section>
  );
}

function From({ from }: { from: string }) {
  const { t } = useTranslation();
  const s = sourceName(from, t);
  return s.url ? <OpenLink small url={s.url} label={s.text} /> : <span className={s.path ? 'font-mono' : undefined}>{s.text}</span>;
}
