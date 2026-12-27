/**
 * Prose — an entry's words, as text: paragraphs, bold and code as Markdown writes them, and the
 * searched words marked. Never HTML and never links: entries often hold `<task_id>`, and what
 * was read from outside must stay words. A bold label ("**Why:**") starts a line of its own.
 *
 * @exports Prose, FoundWords, inALine
 */
import { useMemo, type ReactNode } from 'react';

const LABEL = /[ \t]*(\*\*[^*\n]{1,40}[:：]\*\*)/g;
const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`)/;

/** Every searched word where it stands, whatever its case. */
export function FoundWords({ text, words }: { text: string; words?: string }) {
  const parts = useMemo(() => {
    const each = (words ?? '').trim().split(/\s+/).filter((w) => w.length > 1).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    return each.length ? text.split(new RegExp(`(${each.sort((a, b) => b.length - a.length).join('|')})`, 'gi')) : [text];
  }, [text, words]);
  return <>{parts.map((p, i) => (i % 2 ? <mark key={i}>{p}</mark> : p))}</>;
}

/** A text run into one line, without the marks that only mean something on lines of their own. */
export const inALine = (text: string) => text.split('\n')
  .map((l) => (/^\s*\|?[\s|:-]*\|?\s*$/.test(l) ? '' : l.replace(/^\s*(?:[-*+>]|#{1,6}|\d+[.)])\s+/, '').replace(/^\s*\||\|\s*$/g, '').replace(/\s*\|\s*/g, ' · ').trim()))
  .filter(Boolean).join(' ').replace(/\*\*|`/g, '');

function line(text: string, words?: string): ReactNode[] {
  return text.split(INLINE).map((s, i) => {
    if (i % 2 === 0) return <FoundWords key={i} text={s} words={words} />;
    return s.startsWith('`') ? <code key={i}><FoundWords text={s.slice(1, -1)} words={words} /></code>
      : <b key={i}><FoundWords text={s.slice(2, -2)} words={words} /></b>;
  });
}

export function Prose({ text, words }: { text: string; words?: string }) {
  const paragraphs = text.replace(LABEL, '\n$1').split(/\n{2,}|\n(?=\*\*)/).map((p) => p.trim()).filter(Boolean);
  return <div className="br-prose">{paragraphs.map((p, i) => <p key={i}>{line(p, words)}</p>)}</div>;
}
