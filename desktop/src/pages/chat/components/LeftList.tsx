/**
 * LeftList — what the person asked for that this answer leaves undone, as a quiet list.
 *
 * Source: the ```left block that ends a turn's answer (AGENT.md R18), lifted out by
 * `deriveTurnView` (pages/chat/turnView.ts). It is part of the answer: drawn right under
 * its text, on every answer that has one, and Copy takes it (`leftText`). Plain text,
 * nothing to click. The line above the input counts the same lines (pages/chat/taskState).
 *
 * A long line is cut by the layout (two rows, the whole in its tooltip) and the lines
 * past the fifth are for a screen reader only: nothing said is missing from the page.
 *
 * @exports LeftList, leftText
 */
/* eslint-disable react-refresh/only-export-components */
import { useId } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { tf } from '../tf';

const MAX_SHOWN = 5;

const title = (t: TFunction): string => tf(t, 'chat.left.title', 'Not done yet');

/** The list as plain text, whole, for Copy; '' when nothing is left. */
export const leftText = (t: TFunction, items: string[]): string =>
  (items.length ? [title(t), ...items.map((l) => `- ${l}`)].join('\n') : '');

export function LeftList({ items }: { items: string[] }) {
  const { t } = useTranslation();
  const id = useId();
  if (items.length === 0) return null;
  const rest = items.slice(MAX_SHOWN);
  return (
    <div role="group" aria-labelledby={id} data-testid="left-list" className="text-[var(--color-text-secondary)]">
      <div id={id} className="text-small text-[var(--color-text-muted)] mb-1">{title(t)}</div>
      {/* the bullets and text stand where the answer's own list has them (index.css .markdown-content) */}
      <ul className="list-disc pl-5 text-[14px] leading-[22px] marker:text-[var(--color-text-dim)]">
        {items.map((item, i) => (
          <li key={`${i}-${item}`} className={i < MAX_SHOWN ? 'pl-[0.2rem]' : 'sr-only'}>
            <span className="line-clamp-2 break-words" title={item}>{item}</span>
          </li>
        ))}
      </ul>
      {rest.length > 0 && (
        <div aria-hidden="true" className="pl-[calc(--spacing(5)+0.2rem)] mt-0.5 text-small text-[var(--color-text-muted)]"
          data-testid="left-more" title={rest.join('\n')}>
          {tf(t, 'chat.left.more', '{{count}} more', { count: rest.length })}
        </div>
      )}
    </div>
  );
}
