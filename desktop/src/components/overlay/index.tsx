/**
 * Shared overlay parts — one look for each kind of thing every Left Nav overlay
 * shows (design left-nav-backend-and-visual-system.md V6). Pure presentational:
 * no state, no fetching. Type scale text-meta … text-display, weights 400 / 600,
 * colours only from theme variables (index.css).
 *
 * Exports:
 * - `SectionLabel`  a block heading: meta, 600, uppercase, muted
 * - `Tabs`          underline tabs, optional count per tab
 * - `ViewSwitch`    a few views of one thing in a bar (a page's tabs, a surface's views)
 * - `StatusBadge`   dot + text in one of five tones
 * - `Hint`          one line of muted explanatory text, no box
 * - `TableHead`     a table header row cell style (`tableHeadClass`)
 */
import { createContext, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react';
import clsx from 'clsx';

const TINT = (v: string, pct: number) => `color-mix(in srgb, var(${v}) ${pct}%, transparent)`;

export function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-center gap-2">
      <span className="text-meta font-semibold uppercase tracking-[0.06em] text-[var(--color-text-muted)]">{children}</span>
    </div>
  );
}

export interface TabItem<K extends string> {
  key: K; label: string; count?: number; testid?: string;
  /** the button's id, for a panel that names its tab (aria-labelledby) */
  id?: string;
}

/** The overlay tab bar: a segmented track; the selected tab is a fill, the others lit on
 *  hover, so it reads as a set of switchable views. Arrow keys, Home and
 *  End move the choice; only the selected tab is in the Tab order. ``controls`` names
 *  the panel the tabs switch (aria-controls). */
export function Tabs<K extends string>({ items, value, onChange, label, controls }: {
  items: TabItem<K>[]; value: K; onChange: (k: K) => void; label?: string; controls?: string;
}) {
  const keys = items.map((t) => t.key);
  function onKey(e: ReactKeyboardEvent<HTMLButtonElement>) {
    const i = Math.max(0, keys.indexOf(value));
    const n = keys.length;
    const next = e.key === 'ArrowRight' ? (i + 1) % n : e.key === 'ArrowLeft' ? (i - 1 + n) % n
      : e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : -1;
    if (next < 0) return;
    e.preventDefault();
    onChange(keys[next]);
    (e.currentTarget.parentElement?.children[next] as HTMLElement | undefined)?.focus();
  }
  return (
    // flex-wrap: in an overlay too narrow for every tab the row wraps, so no tab is cut
    // off behind a scroll the person cannot see
    <div role="tablist" aria-label={label}
      className="inline-flex max-w-full flex-wrap items-center gap-0.5 rounded-2xl p-[3px]"
      style={{ background: TINT('--color-text', 6) }}>
      {items.map((t) => {
        const on = t.key === value;
        return (
          <button key={t.key} type="button" role="tab" aria-selected={on} data-testid={t.testid} id={t.id}
            aria-controls={controls} tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.key)} onKeyDown={onKey}
            className={clsx(
              'inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 whitespace-nowrap rounded-[13px] px-3 text-body transition-colors',
              'focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--color-primary)]',
              on ? 'font-semibold text-[var(--color-text)]'
                 : 'text-[var(--color-text-muted)] hover:bg-[color-mix(in_srgb,var(--color-text)_6%,transparent)] hover:text-[var(--color-text)]')}
            style={on ? { background: TINT('--color-text', 13) } : undefined}>
            {t.label}
            {t.count != null && (
              <span data-testid={t.testid ? `${t.testid}-count` : undefined}
                className="rounded-full px-1.5 text-meta font-semibold leading-[18px] tabular-nums"
                style={{ background: TINT('--color-text', 10) }}>
                {t.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

/** The place at the right end of the page's bar (OverlayHost) for the shown surface's own
 *  controls (drawn there with a portal); null where there is no page around it (a surface rendered on its own). */
export const HeaderSlotContext = createContext<HTMLElement | null>(null);

/** A few views of one thing, in a bar: one track, the shown view a fill (`.view-switch`). */
export function ViewSwitch<K extends string>({ items, value, onChange, label, testid }: {
  items: Array<Pick<TabItem<K>, 'key' | 'label' | 'testid'>>; value: K; onChange: (k: K) => void; label?: string; testid?: string;
}) {
  // the arrows move along the switch, Enter or Space chooses: choosing a page moves the
  // focus into it, so a choice made by an arrow would end the walk along the switch
  const move = (e: ReactKeyboardEvent<HTMLButtonElement>) => {
    const all = [...(e.currentTarget.parentElement?.children ?? [])] as HTMLElement[];
    const i = all.indexOf(e.currentTarget);
    const to = e.key === 'ArrowRight' ? (i + 1) % all.length : e.key === 'ArrowLeft' ? (i - 1 + all.length) % all.length
      : e.key === 'Home' ? 0 : e.key === 'End' ? all.length - 1 : -1;
    if (to < 0) return;
    e.preventDefault();
    all[to].focus();
  };
  return (
    <div role="tablist" aria-label={label} data-testid={testid} className="view-switch">
      {items.map((i) => (
        <button key={i.key} type="button" role="tab" aria-selected={i.key === value}
          tabIndex={i.key === value ? 0 : -1} onKeyDown={move} data-testid={i.testid} onClick={() => onChange(i.key)}>
          {i.label}
        </button>
      ))}
    </div>
  );
}

export type Tone = 'neutral' | 'success' | 'warning' | 'error' | 'primary';
const TONE_VAR: Record<Tone, string> = {
  neutral: '--color-text-muted',
  success: '--color-status-success',
  warning: '--color-status-warning',
  error: '--color-status-error',
  primary: '--color-primary',
};

export function StatusBadge({ tone = 'neutral', children, testid }: {
  tone?: Tone; children: ReactNode; testid?: string;
}) {
  const v = TONE_VAR[tone];
  return (
    <span data-testid={testid} data-tone={tone}
      className="inline-flex items-center gap-1.5 text-meta whitespace-nowrap"
      style={{ color: `var(${v})` }}>
      <span aria-hidden className="w-1.5 h-1.5 rounded-full shrink-0" style={{ background: `var(${v})` }} />
      {children}
    </span>
  );
}

export function Hint({ children }: { children: ReactNode }) {
  return <p className="text-small text-[var(--color-text-muted)]">{children}</p>;
}

/** A table header cell: meta, 600, uppercase, muted. A sorted column adds an arrow only. */
export const tableHeadClass =
  'text-meta font-semibold uppercase tracking-[0.06em] text-[var(--color-text-muted)] text-left';
