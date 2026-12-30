/**
 * api: what every part of the publishing page shares: the page as it was read, one action at a
 * time with its refusal said in words, and the note's own words while they are changed.
 *
 * `useDo`: a press runs once; the page, the roster and the open note are read again before the
 * next one is taken, so nobody acts on what is no longer so.
 * `useNoteEdit`: title, text and topics changed in place. What is typed is held with the Bots
 * page's other drafts (kit `edits`), so looking elsewhere loses nothing. It is saved when the
 * field is left and before an upload; only what was changed is sent. When the same field was
 * changed elsewhere meanwhile (a chat may), nothing is sent: both are there, the person picks.
 * What of a note is typed into is its `Shape`: these three, or the texts of one made of texts.
 *
 * @exports PublishContext, ELSEWHERE, usePublish, useDo, useMake, useMakeNext, useNote, useHeld, isEnter, useNoteEdit, type NoteEditing, type Shape
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { invalidateOverlay } from '../../components/layout/overlayQueries';
import { isApiError } from '../../services/api';
import { socialService, type Note, type NoteEdit, type NoteRow, type SocialPage } from './social';
import { useBots } from '../../components/bots/kit';
import { FIELDS, tagsOf, textOf, type Field } from './model';
import { refusalOf, refusalText } from './words';
import { noteQuery } from './queries';

export type Run = (key: string, act: () => Promise<unknown>, said?: string) => Promise<boolean>;

/** `say`: how a refusal is said, for a page that has words of its own. */
export function useDo(say = refusalText): { run: Run; busy: string | null } {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { notify } = useBots();
  const [busy, setBusy] = useState<string | null>(null);
  const on = useRef(false);
  // a button is off while its action runs, which takes the keyboard off it: put back afterwards
  const pressed = useRef<Element | null>(null);
  useEffect(() => {
    const at = pressed.current;
    if (busy || !at) return;
    pressed.current = null;
    if (document.activeElement === document.body && at.isConnected) (at as HTMLElement).focus?.({ preventScroll: true });
  }, [busy]);
  const run = useCallback<Run>(async (key, act, said) => {
    if (on.current) return false;
    on.current = true;
    pressed.current = document.activeElement;
    setBusy(key);
    try {
      await act();
      if (said) notify(said);
      return true;
    } catch (e) {
      notify(say(e, t));
      return false;
    } finally {
      await invalidateOverlay(qc, 'bots');
      on.current = false;
      setBusy(null);
    }
  }, [qc, notify, t, say]);
  return { run, busy };
}

export interface PublishApi {
  platform: string;
  /** its name in the UI language */
  name: string;
  page: SocialPage;
  run: Run;
  /** what runs now, `ELSEWHERE` where the Bot does not run: nothing here can be changed then */
  busy: string | null;
  /** the page of one published note */
  openNote: (id: string) => void;
}
export const ELSEWHERE = 'elsewhere';
export const PublishContext = createContext<PublishApi | null>(null);
export function usePublish(): PublishApi {
  const api = useContext(PublishContext);
  if (!api) throw new Error('a part of the publishing page is rendered outside it');
  return api;
}

/** Enter, but not the one that ends a word of an input method. */
export const isEnter = (e: KeyboardEvent) => e.key === 'Enter' && !e.nativeEvent.isComposing && e.keyCode !== 229;

/** "Write now": what is said is what came of it; without the AI it waits and nothing has begun. */
export function useMake(): (topic?: string) => void {
  const { t } = useTranslation();
  const { platform, run } = usePublish();
  const { notify } = useBots();
  return (topic) => { void run('make', async () => {
    const made = await socialService.make(platform, topic);
    notify(t(made?.result === 'waiting' ? 'ui.Publish.nothing_waiting' : 'ui.Publish.startedWriting'));
  }); };
}

/** "Make it the next post": the comment, with those like it, becomes a topic, and that one is
 *  marked as the next. */
export function useMakeNext(): (comment: string) => void {
  const { t } = useTranslation();
  const { platform, run } = usePublish();
  return (comment) => { void run('topic', async () => {
    const { id } = await socialService.commentTopic(platform, comment);
    await socialService.topic(platform, id, { state: 'next' });
  }, t('ui.Publish.madeNext')); };
}

/** One note whole, read again whenever the list says it changed: a chat edited it, its numbers
 *  came in, or its comments were read while its page was open. `also`: what else of the row says so. */
export function useNote(row: NoteRow, also = '') {
  const { platform, page } = usePublish();
  const q = useQuery(noteQuery(platform, row.id));
  const stamp = `${row.state} ${row.edited_at} ${row.last_read?.at} ${row.judgment} ${row.media} ${!!page.learning} ${also}`;
  const seen = useRef(stamp);
  const { refetch } = q;
  useEffect(() => {
    if (seen.current === stamp) return;
    seen.current = stamp;
    void refetch();
  }, [stamp, refetch]);
  return q;
}

/** Something half filled in (the setup, numbers read from a picture), kept with the page's other
 *  drafts: a look elsewhere, or Escape, loses none of it. The third is how it is right now, for
 *  what goes on after a wait. */
export function useHeld<T>(key: string): [T | null, (v: T | null) => void, () => T | null] {
  const { edits, setEdit, editOf } = useBots();
  const text = edits[key]?.text;
  const value = useMemo(() => (text === undefined ? null : JSON.parse(text) as T), [text]);
  const hold = useCallback((v: T | null) => setEdit(key, v === null ? null : { text: JSON.stringify(v), draftId: null }), [setEdit, key]);
  const now = useCallback(() => { const e = editOf(key); return e ? JSON.parse(e.text) as T : null; }, [editOf, key]);
  return [value, hold, now];
}

/** The fields of a note, and what is stored when some of them were changed. */
export interface Shape<F extends string, N extends Note = Note> {
  fields: (note: N) => readonly F[];
  text: (note: N, f: F) => string;
  same: (f: F, a: string, b: string) => boolean;
  values: (note: N, sent: Partial<Record<F, string>>) => Partial<N> & Omit<NoteEdit, 'edited_at'>;
}
const WORDS: Shape<Field> = {
  fields: () => FIELDS,
  text: textOf,
  same: (f, a, b) => (f === 'tags' ? tagsOf(a).join(' ') === tagsOf(b).join(' ') : a === b),
  values: (_note, sent) => ({ ...(sent.title !== undefined && { title: sent.title }), ...(sent.body !== undefined && { body: sent.body }), ...(sent.tags !== undefined && { tags: tagsOf(sent.tags) }) }),
};

export interface NoteEditing<F extends string = Field> {
  text: (f: F) => string;
  set: (f: F, text: string) => void;
  /** the fields that differ from what is stored */
  edited: Partial<Record<F, string>>;
  /** changed here and elsewhere: what is stored now, by field */
  conflict: Partial<Record<F, string>>;
  /** true once everything typed is stored */
  save: () => Promise<boolean>;
  saving: boolean;
  problem: string;
  /** end a conflict: keep what was typed, or take what is stored */
  settle: (keep: 'mine' | 'theirs') => void;
}

export function useNoteEdit(platform: string, note: Note): NoteEditing;
export function useNoteEdit<F extends string, N extends Note>(platform: string, note: N, shape: Shape<F, N>): NoteEditing<F>;
export function useNoteEdit(platform: string, note: Note, shape: Shape<string> = WORDS as Shape<string>): NoteEditing<string> {
  const { same, text: textOf } = shape;
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { setEdit, editOf } = useBots();
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState('');
  const { queryKey } = noteQuery(platform, note.id);
  const keyOf = useCallback((f: string) => `${platform}/${note.id}/${f}`, [platform, note.id]);
  const stored = useCallback(() => qc.getQueryData<Note>(queryKey) ?? note, [qc, note, queryKey]);

  // an edit remembers the text it began from (`draftId`): stored text that is neither that nor
  // what was typed came from somewhere else. One put back to where it began is no edit.
  const typed = (n: Note, f: string) => {
    const e = editOf(keyOf(f));
    return e && !same(f, e.text, textOf(n, f)) && !same(f, e.text, e.draftId ?? '') ? e : undefined;
  };
  const clashes = (n: Note, f: string) => { const e = typed(n, f); return !!e && !same(f, e.draftId ?? '', textOf(n, f)); };
  const all = (n: Note, of: (f: string) => string | undefined): Partial<Record<string, string>> =>
    Object.fromEntries(shape.fields(n).flatMap((f) => { const x = of(f); return x === undefined ? [] : [[f, x]]; }));
  const edited = all(note, (f) => typed(note, f)?.text);
  const conflict = saving ? {} : all(note, (f) => (clashes(note, f) ? textOf(note, f) : undefined));

  // until nothing typed is left: what is typed while a save is on its way is part of it
  const once = async (): Promise<boolean> => {
    let refused = 0;
    for (;;) {
      const now = stored();
      const sent = all(now, (f) => typed(now, f)?.text);
      const changed = Object.keys(sent);
      if (!changed.length) { setProblem(''); return true; }
      if (changed.some((f) => clashes(now, f))) return false;
      const values = shape.values(now, sent);
      setSaving(true);
      try {
        await socialService.edit(platform, note.id, { ...values, edited_at: now.edited_at });
      } catch (e) {
        await qc.refetchQueries({ queryKey, exact: true });
        refused += 1;
        // it was changed since it was read; in another field that is no conflict: once more
        if (isApiError(e) && e.statusCode === 409 && refusalOf(e).code !== 'uploading' && (refused < 2 || changed.some((f) => clashes(stored(), f)))) continue;
        setProblem(refusalText(e, t));
        return false;
      } finally {
        setSaving(false);
      }
      // what was typed while it was being saved goes on from what was saved
      for (const f of changed) {
        const e = editOf(keyOf(f));
        if (e) setEdit(keyOf(f), same(f, e.text, sent[f] ?? '') ? null : { text: e.text, draftId: sent[f] ?? '' });
      }
      qc.setQueryData<Note>(queryKey, (n) => n && { ...n, ...values });
      await invalidateOverlay(qc, 'bots');
    }
  };
  // one save after the other: two fields left in a row are two saves, never a conflict with oneself
  const line = useRef<Promise<boolean>>(Promise.resolve(true));
  const latest = useRef(once);
  latest.current = once;
  const save = useCallback(() => { line.current = line.current.then(() => latest.current()); return line.current; }, []);
  // left without leaving the field (another Bot by the keyboard, the page closed)
  useEffect(() => () => { void save(); }, [save]);

  return {
    text: (f) => {
      const e = editOf(keyOf(f));
      return e && (typed(note, f) || same(f, e.text, textOf(note, f))) ? e.text : textOf(note, f);
    },
    set: (f, text) => setEdit(keyOf(f), { text, draftId: typed(note, f)?.draftId ?? textOf(note, f) }),
    edited, conflict, saving, problem, save,
    settle: (keep) => {
      for (const f of shape.fields(note)) {
        const e = clashes(note, f) && editOf(keyOf(f));
        if (e) setEdit(keyOf(f), keep === 'mine' ? { ...e, draftId: textOf(note, f) } : null);
      }
      if (keep === 'mine') void save();
    },
  };
}
