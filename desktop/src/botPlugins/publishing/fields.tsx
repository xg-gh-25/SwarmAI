/**
 * fields: the boxes the setup form and the settings share: a line of text or a few, the words
 * that must not appear, the folders. Only a folder named here is ever read for a note.
 *
 * `Row`: one setting behind the gear: what it is now, and its field once "change" is pressed.
 *
 * @exports Live, Box, Lines, Banned, Sources, Bar, Language, HourBox, Fixed, Row, refusedOf, type Refused
 */
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { isDesktop } from '../../services/tauri';
import type { SocialSettings } from './social';
import { Act, Tag } from '../../components/look';
import { isEnter, useHeld } from './api';
import { newLineId } from './model';
import { fieldOf, refusalText } from './words';

const BARS = [7, 8, 9, 10];
const PATTERNS = ['*.md', '*.txt'];

/** What was refused, by field; `''`: it named none. */
export type Refused = Record<string, string>;
/** The field a refusal is about, else `field`. */
export const refusedOf = (e: unknown, t: Parameters<typeof refusalText>[1], field = '', say = refusalText): Refused =>
  ({ [fieldOf(e) || field]: say(e, t) });

/** `live`: a form that is sent as a whole takes text as it is typed; else each change is saved,
 *  so it is taken when its box is left. */
export const Live = createContext(false);

export function Box({ value, onDone, label, placeholder, long, hour, testid }: {
  value: string; onDone: (text: string) => void; label: string; placeholder?: string; long?: boolean; /** a time of the day */ hour?: boolean; testid: string;
}) {
  const live = useContext(Live);
  const [text, put] = useState(value);
  useEffect(() => { put((now) => (now.trim() === value ? now : value)); }, [value]);
  const done = (now = text) => { if (now.trim() !== value) onDone(now.trim()); };
  // Escape and the keys between Bots leave the page without leaving the box
  const last = useRef(done);
  last.current = done;
  useEffect(() => () => last.current(), []);
  const setText = (now: string) => { put(now); if (live) done(now); };
  const same = { value: text, 'aria-label': label, placeholder, 'data-testid': testid, onBlur: () => done() };
  return long ? <textarea {...same} rows={3} className="pb-input" onChange={(e) => setText(e.target.value)} />
    : <input {...same} type={hour ? 'time' : 'text'} className={`pb-input${hour ? ' pb-time' : ''}`} onChange={(e) => setText(e.target.value)}
      onKeyDown={(e) => { if (isEnter(e)) { e.preventDefault(); done(); } }} />;
}

/** The subjects of a form that is sent as a whole. */
const MAX_LINES = 8;
export function Lines({ of, onChange }: { of: SocialSettings['lines']; onChange: (lines: SocialSettings['lines']) => void }) {
  const { t } = useTranslation();
  const change = (id: string, what: Partial<SocialSettings['lines'][number]>) => onChange(of.map((r) => (r.id === id ? { ...r, ...what } : r)));
  return (
    <div className="pb-list" data-testid="publish-set-lines">
      {of.map((r, i) => (
        <div key={r.id} className="pb-line">
          <Box value={r.name} label={t('ui.Publish.lineName')} placeholder={t('ui.Publish.lineNameHint')} testid={`publish-line-name-${i}`} onDone={(name) => change(r.id, { name })} />
          <Box value={r.about} label={t('ui.Publish.lineAbout')} placeholder={t('ui.Publish.lineAboutHint')} testid={`publish-line-about-${i}`} onDone={(about) => change(r.id, { about })} />
          {of.length > 1 && <Act small icon="close" aria-label={t('ui.Publish.removeLine', { name: r.name || i + 1 })} title={t('ui.Publish.remove')} onClick={() => onChange(of.filter((x) => x.id !== r.id))} />}
        </div>
      ))}
      {of.length < MAX_LINES && <div><Act small icon="add" onClick={() => onChange([...of, { id: newLineId(), name: '', about: '' }])} data-testid="publish-add-line">{t('ui.Publish.addLine')}</Act></div>}
    </div>
  );
}

/** Words, or another list of short texts: then with a `label` of its own and `split` at what parts them. */
export function Banned({ of, onChange, label, testid = 'publish-add-word', split = /[,，、\n]/ }: { of: string[]; onChange: (words: string[]) => void; label?: string; testid?: string; split?: RegExp }) {
  const { t } = useTranslation();
  return (
    <div className="pb-list">
      {of.length > 0 && <div className="flex flex-wrap gap-1.5">{of.map((w) => (
        <Tag key={w}>{w}<button type="button" className="text-[var(--color-text-muted)] hover:text-[var(--color-text)]" aria-label={t('ui.BotSettings.removeName', { name: w })} onClick={() => onChange(of.filter((x) => x !== w))}>×</button></Tag>
      ))}</div>}
      <AddText label={label ?? t('ui.Publish.addWord')} testid={testid} onLeave onAdd={(text) => onChange([...new Set([...of, ...text.split(split).map((x) => x.trim()).filter(Boolean)])])} />
    </div>
  );
}

/** `onLeave`: what is typed is added when the box is left too. Not so for a folder: half a path
 *  can be a folder of its own, and what is read from is only ever chosen; it stays in its box. */
function AddText({ label, testid, mono, onLeave, onAdd }: { label: string; testid: string; mono?: boolean; onLeave?: boolean; onAdd: (text: string) => void }) {
  const { t } = useTranslation();
  const [typed, hold] = useHeld<string>(`publish/${testid}`);
  const text = typed ?? '';
  const setText = (now: string) => hold(now || null);
  const add = () => { if (text.trim()) { onAdd(text.trim()); setText(''); } };
  const left = useRef(add);
  left.current = onLeave ? add : () => undefined;
  useEffect(() => () => left.current(), []);
  return (
    <div className="flex items-center gap-2">
      <input className={`pb-input${mono ? ' font-mono' : ''}`} value={text} placeholder={label} aria-label={label} spellCheck={false} data-testid={testid} onChange={(e) => setText(e.target.value)} onBlur={() => left.current()}
        // Enter adds; it never sends the form this stands in
        onKeyDown={(e) => { if (isEnter(e)) { e.preventDefault(); add(); } }} />
      {text.trim() && <Act small icon="add" onClick={add} data-testid={`${testid}-go`}>{t('ui.BotSettings.add')}</Act>}
    </div>
  );
}

/** Folders chosen in the system's dialog, or typed where there is none. */
export function Sources({ of, onChange }: { of: SocialSettings['sources']; onChange: (sources: SocialSettings['sources']) => void }) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);
  // the dialog can stand open for long: what is added to is the list as it is then
  const now = useRef({ of, onChange });
  now.current = { of, onChange };
  const add = (paths: string[]) => {
    const { of: had, onChange: put } = now.current;
    put([...had, ...paths.filter((p, i) => paths.indexOf(p) === i && !had.some((x) => x.path === p)).map((path) => ({ path, pattern: '*.md' }))]);
  };
  const choose = async () => {
    setFailed(false);
    try {
      const { open } = await import('@tauri-apps/plugin-dialog');
      const picked: string | string[] | null = await open({ directory: true, multiple: true, title: t('ui.Publish.addFolder') });
      if (picked?.length) add(Array.isArray(picked) ? picked : [picked]);
    } catch {
      setFailed(true);
    }
  };
  return (
    <div className="pb-list" data-testid="publish-set-sources">
      {of.map((x, i) => (
        <div key={x.path} className="pb-source" data-testid="publish-source">
          <span className="font-mono">{x.path}</span>
          <select className="pb-input" value={x.pattern} aria-label={t('ui.Publish.pattern', { path: x.path })} data-testid={`publish-pattern-${i}`} onChange={(e) => onChange(of.map((y, n) => (n === i ? { ...y, pattern: e.target.value } : y)))}>
            {[...new Set([...PATTERNS, x.pattern])].map((p) => <option key={p} value={p}>{p === '*.md' ? t('ui.Publish.files_md') : p === '*.txt' ? t('ui.Publish.files_txt') : p}</option>)}
          </select>
          <Act small icon="close" aria-label={t('ui.Publish.removeFolder', { path: x.path })} title={t('ui.Publish.remove')} onClick={() => onChange(of.filter((_, n) => n !== i))} />
        </div>
      ))}
      {isDesktop() && <div><Act small icon="create_new_folder" onClick={() => { void choose(); }} data-testid="publish-add-folder">{t('ui.Publish.addFolder')}</Act></div>}
      {(!isDesktop() || failed) && <AddText mono label={t('ui.Publish.typeFolder')} testid="publish-type-folder" onAdd={(path) => add([path])} />}
      {failed && <p className="bt-note" data-tone="error" role="alert">{t('ui.Publish.pickerFailed')}</p>}
    </div>
  );
}

/** The lowest score of the review a note may have. */
export function Bar({ of, onChange }: { of: number; onChange: (n: number) => void }) {
  const { t } = useTranslation();
  return (
    <div className="lk-seg" role="group" aria-label={t('ui.Publish.bar')}>
      {BARS.map((n) => <button key={n} type="button" aria-pressed={of === n} onClick={() => onChange(n)} data-testid={`publish-set-bar-${n}`}>{n}</button>)}
    </div>
  );
}

export function Language({ of, onChange }: { of: string; onChange: (l: string) => void }) {
  const { t } = useTranslation();
  return (
    <div className="lk-seg" role="group" aria-label={t('ui.Publish.language')}>
      {(['zh', 'en'] as const).map((l) => <button key={l} type="button" aria-pressed={of === l} onClick={() => onChange(l)}>{t(`ui.Publish.language_${l}`)}</button>)}
    </div>
  );
}

export function HourBox({ of, onChange }: { of: string; onChange: (at: string) => void }) {
  const { t } = useTranslation();
  // not at every change: 19:00 is typed over 01:00, and an hour that has passed is one to write at
  return <Box hour value={of} label={t('ui.Publish.at')} testid="publish-set-at" onDone={(at) => { if (at) onChange(at); }} />;
}

/** Where the Bot does not run its settings are only looked at. */
export const Fixed = createContext(false);

/** One row: what it is, what it is now, and its field once "change" is pressed (without a field
 *  it only says how it is). `start`: open
 *  from the first, for one just added. `also`: another thing to do there. */
export function Row({ id, name, now, said, also, start = false, children }: {
  id: string; name: string; now: ReactNode; said?: ReactNode; also?: ReactNode; start?: boolean; children?: ReactNode;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(start);
  const fixed = useContext(Fixed);
  const field = useRef<HTMLDivElement>(null);
  // to what is typed or chosen, never to a button that takes something away
  useEffect(() => { if (open) field.current?.querySelector<HTMLElement>('input, textarea, select, [aria-pressed="true"]')?.focus(); }, [open]);
  return (
    <div className="pb-set" data-row={id}>
      <b>{name}</b>
      <div className="pb-now">{now}</div>
      <div className="lk-acts">
        {also}
        {children && !fixed && <Act small icon={open ? 'check' : 'edit'} aria-expanded={open} aria-label={`${t(open ? 'ui.Publish.done' : 'ui.Publish.change')}${t('ui.Bots.colon')}${name}`} onClick={() => setOpen(!open)} data-testid={`publish-change-${id}`}>{t(open ? 'ui.Publish.done' : 'ui.Publish.change')}</Act>}
      </div>
      {(open || said) && <div className="pb-edit" ref={field}>{open && children}{said}</div>}
    </div>
  );
}
