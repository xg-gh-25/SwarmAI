/**
 * drafts — ToDos being edited: what each form started from (`was`) and what it holds now, for as
 * long as the app runs. Closing the row, opening another, deciding something else or leaving
 * the page never loses what was typed: only Save and Cancel end a changed draft. One in which
 * nothing was changed ends with its form. A field the person did not touch follows the ToDo.
 *
 * @exports TodoDraft, TodoFields, todoDrafts, useTodoDraft, draftChanged, clashes
 */
import { useSyncExternalStore } from 'react';
import type { Priority, ToDo } from '../../../types/todo';
import { parseWorkPacket } from '../../layout/todoWorkPacket';
import { dueDay } from './todo';

export interface TodoFields { title: string; priority: Priority; due: string; description: string; next: string }
type Key = keyof TodoFields;
export interface TodoDraft { was: TodoFields; now: TodoFields }

const fieldsOf = (t: ToDo): TodoFields => ({ title: t.title, priority: t.priority, due: dueDay(t), description: t.description ?? '',
  next: String(parseWorkPacket(t.linkedContext)?.next_step ?? '') });

let held: Record<string, TodoDraft> = {};
const listeners = new Set<() => void>();
const put = (next: Record<string, TodoDraft>) => { held = next; listeners.forEach((l) => l()); };

const shown = new Set<string>();
const KEYS: Key[] = ['title', 'priority', 'due', 'description', 'next'];
const touched = ({ was, now }: TodoDraft, k: Key) => was[k] !== now[k];
export const draftChanged = (d: TodoDraft): boolean => KEYS.some((k) => touched(d, k));
/** What the person changed and somebody else changed too, to something else. */
export const clashes = (d: TodoDraft, stored: ToDo): Array<[Key, string]> => {
  const s = fieldsOf(stored);
  return KEYS.filter((k) => touched(d, k) && s[k] !== d.was[k] && s[k] !== d.now[k]).map((k) => [k, s[k]]);
};

export const todoDrafts = {
  start: (t: ToDo) => { if (!held[t.id]) { const f = fieldsOf(t); put({ ...held, [t.id]: { was: f, now: f } }); } },
  change: (id: string, now: Partial<TodoFields>) => { const d = held[id]; if (d) put({ ...held, [id]: { ...d, now: { ...d.now, ...now } } }); },
  /** The ToDo as it is now: under what was not touched, or (`all`) under everything, so that
   *  what the person typed is a change of this one. */
  follow: (t: ToDo, all = false) => {
    const d = held[t.id];
    if (!d) return;
    const f = fieldsOf(t), was = { ...d.was }, now = { ...d.now };
    let moved = false;
    for (const k of KEYS) {
      if (was[k] === f[k] || (!all && touched(d, k))) continue;
      if (!touched(d, k)) Object.assign(now, { [k]: f[k] });
      Object.assign(was, { [k]: f[k] });
      moved = true;
    }
    if (moved) put({ ...held, [t.id]: { was, now } });
  },
  /** While its form is drawn; an unchanged one ends with it. */
  show: (id: string) => {
    shown.add(id);
    return () => {
      shown.delete(id);
      // later: a form drawn again at once (React's check in development) is not closed
      queueMicrotask(() => { const d = held[id]; if (d && !shown.has(id) && !draftChanged(d)) todoDrafts.end(id); });
    };
  },
  /** Written as `sent`. True when nothing was typed since, so it is over. */
  saved: (id: string, sent: TodoFields): boolean => {
    const d = held[id];
    if (d && d.now !== sent) { put({ ...held, [id]: { was: sent, now: d.now } }); return false; }
    todoDrafts.end(id);
    return true;
  },
  end: (id: string) => { const next = { ...held }; delete next[id]; put(next); },
  /** Tests start with none. */
  reset: () => { shown.clear(); put({}); },
};
export const useTodoDraft = (id: string): TodoDraft | undefined =>
  useSyncExternalStore((l) => { listeners.add(l); return () => { listeners.delete(l); }; }, () => held[id]);
