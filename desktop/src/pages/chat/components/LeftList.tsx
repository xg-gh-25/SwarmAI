/**
 * LeftList — what the person asked for that is still open after this answer, as a small
 * note: a quiet checklist with nothing ticked.
 *
 * Source: the ```left block that ends a turn's answer (AGENT.md R18), lifted out by
 * `deriveTurnView` (pages/chat/turnView.ts). The last answer's stands at the turn's end,
 * after what was done (the output card) and before the next steps; an earlier answer's
 * under its text (AssistantMessageView). Copy takes it (`leftText`). Plain text, nothing to
 * click. The line above the input counts the same lines (pages/chat/taskState) under the
 * same mark.
 *
 * Its shape tells it from what is around it: a tint with no border and only as wide as its
 * words, one step smaller and quieter than the answer (the output card is a full-width
 * outline, a next step a pill). A line says what is open, then, quieter, who or what it
 * waits for (`splitLeft`). The mark is drawn, not a list marker: WebKit draws none next to
 * a clamped line.
 *
 * A long line is cut by the layout (three rows: what it waits for ends it, the whole in its tooltip) and the lines
 * past the fifth are for a screen reader only: nothing said is missing from the page.
 *
 * @exports LeftList, LeftMark, leftText
 */
/* eslint-disable react-refresh/only-export-components */
import { useId } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { tf } from '../tf';
import { splitLeft } from '../turnView';

const MAX_SHOWN = 5;

const title = (t: TFunction): string => tf(t, 'chat.left.title', 'Still open');

/** The list as plain text, whole, for Copy; '' when nothing is left. */
export const leftText = (t: TFunction, items: string[]): string =>
  (items.length ? [title(t), ...items.map((l) => `- ${l}`)].join('\n') : '');

/** The sign of something still open: the list, the line above the input and the tab. */
export function LeftMark({ size = 12 }: { size?: number }) {
  return (
    <svg viewBox="0 0 12 12" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.3" className="flex-shrink-0">
      <circle cx="6" cy="6" r="4.6" />
    </svg>
  );
}

export function LeftList({ items }: { items: string[] }) {
  const { t } = useTranslation();
  const id = useId();
  if (items.length === 0) return null;
  const rest = items.slice(MAX_SHOWN);
  return (
    <div role="group" aria-labelledby={id} data-testid="left-list"
      className="w-fit max-w-full rounded-lg pl-3 pr-4 py-2.5 bg-[color-mix(in_srgb,var(--color-text)_4%,transparent)]">
      <div id={id} className="text-meta text-[var(--color-text-muted)]">{title(t)}</div>
      <ul className="mt-1.5 space-y-1.5 text-[12.5px] leading-[20px]">
        {items.map((item, i) => {
          const { what, waits } = splitLeft(item);
          return (
            <li key={`${i}-${item}`} title={item} className={i < MAX_SHOWN ? 'flex gap-1.5' : 'sr-only'}>
              <span aria-hidden="true" className="h-[20px] flex-shrink-0 flex items-center text-[var(--color-text-muted)]"><LeftMark size={10} /></span>
              <span className="min-w-0 line-clamp-3 break-words text-[var(--color-text-secondary)]">
                {what}
                {waits && ' '}
                {waits && <span className="ml-1.5 text-[var(--color-text-muted)]">{waits}</span>}
              </span>
            </li>
          );
        })}
      </ul>
      {rest.length > 0 && (
        <div aria-hidden="true" className="mt-1.5 pl-[15px] text-meta text-[var(--color-text-muted)]"
          data-testid="left-more" title={rest.join('\n')}>
          {tf(t, 'chat.left.more', '{{count}} more', { count: rest.length })}
        </div>
      )}
    </div>
  );
}
