/** memoryEntryText — an entry's text as it is read: its bold and its code, its lines, nothing
 *  else. Everything stays text (React escapes it): entries often hold `<task_id>`.
 *
 *  - `EntryText`  the text of an opened entry
 *  - `Inline`     the same marks in a title
 *
 *  @exports EntryText, Inline */
import type { ReactNode } from 'react';
import { Marked } from '../kit';

const MARKS = /(\*\*[^*\n]+\*\*|`[^`\n]+`)/;

export function Inline({ text, words = '' }: { text: string; words?: string }) {
  const parts: ReactNode[] = text.split(MARKS).map((s, i) => {
    if (i % 2 === 0) return s && <Marked key={i} text={s} words={words} />;
    return s[0] === '`' ? <code key={i}><Marked text={s.slice(1, -1)} words={words} /></code>
      : <b key={i}><Marked text={s.slice(2, -2)} words={words} /></b>;
  });
  return <>{parts}</>;
}

export function EntryText(props: { text: string; words?: string }) {
  return <p className="bv-text"><Inline {...props} /></p>;
}
