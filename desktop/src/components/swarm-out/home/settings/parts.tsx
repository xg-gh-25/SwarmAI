/**
 * parts — what the rows of the Settings view are built from: a machine's row (``MachineRow``),
 * its state, its facts, the strip that says what it needs, the command that reaches it, a
 * setting with its label, and the button looks they share.
 *
 * ``Compact``: the panel is narrow (the dashboard's `compact`): a setting then puts its label
 * above its value, and a command wraps.
 */
import { createContext, useContext, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { copyToClipboard } from '../../../../utils/clipboard';
import { TONE_VAR, type Tone } from '../../tone';
import { reducedMotion } from '../grow';

export const muted = 'text-[var(--color-text-muted)]';
export const dim = 'text-[var(--color-text-dim)]';
export const link = 'text-[var(--color-primary)] hover:underline disabled:opacity-50';
export const quiet = `${muted} hover:text-[var(--color-text)] hover:underline disabled:opacity-50`;
export const danger = 'text-[var(--color-status-error)] hover:underline disabled:opacity-50';
/** A box that opens in place (a form, a sign-in). */
export const box = 'sh-box';
export const select = 'border border-[var(--color-border)] rounded-md px-2 py-1 bg-[var(--color-card)] text-body disabled:opacity-50';
/** The one style of an attention strip's action, and of a confirm. */
export const primaryBtn = 'btn-sm btn-primary disabled:opacity-50';
export const plainBtn = 'btn-sm border border-[var(--color-border)] hover:bg-[var(--color-hover)] disabled:opacity-50';
/** A command bar's own buttons: quiet text actions at its right. */
export const barBtn = 'flex-none text-small font-semibold text-[var(--color-primary)] hover:underline disabled:opacity-50';

/** Whether the panel is narrow (the dashboard's `compact`, below COMPACT_BELOW): a drawer row
 *  then puts its label above its value, and a command wraps. */
export const Compact = createContext(false);

/** One row of a drawer: its short label (96 px), then its value; stacked when narrow. */
export function Field({ label, children, testId }: { label: string; children: React.ReactNode; testId?: string }) {
  const compact = useContext(Compact);
  return (
    <div className={`flex ${compact ? 'flex-col gap-1' : 'gap-3 items-baseline'} min-w-0`} data-testid={testId} data-compact={compact || undefined}>
      <span className={`${compact ? '' : 'w-[96px] flex-none'} ${muted}`}>{label}</span>
      <div className="flex-1 min-w-0 text-[var(--color-text-secondary)]">{children}</div>
    </div>
  );
}

/** A machine's state: a 7 px dot with a soft ring in its tone, and one word. */
export function StateMark({ tone, word, testId }: { tone: Tone; word: string; testId: string }) {
  const c = TONE_VAR[tone];
  const loud = tone === 'error' || tone === 'attention';
  return (
    <span className="inline-flex items-center gap-2 min-w-0 text-small" style={{ color: loud ? c : 'var(--color-text-secondary)' }}>
      <span aria-hidden className="flex-none w-[7px] h-[7px] rounded-full" style={{ background: c, boxShadow: `0 0 0 3px color-mix(in srgb, ${c} 22%, transparent)` }} />
      <span className="truncate" data-testid={testId}>{word}</span>
    </span>
  );
}

/** "Copy" that says "Copied" for a moment once the clipboard took *value*. */
export function CopyButton({ value, testId, className = barBtn }: { value: string; testId: string; className?: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  return (
    <button type="button" className={className} data-testid={testId}
      onClick={() => void copyToClipboard(value).then((ok) => { if (ok) { setCopied(true); window.setTimeout(() => setCopied(false), 1500); } })}>
      {copied ? t('swarmOut.setup.copied') : t('swarmOut.setup.copy')}
    </button>
  );
}

/** How to reach a machine: the command (or address) in
 *  12.5 px monospace, never cut (it wraps when it must, anywhere when the panel is narrow),
 *  its buttons at its right. */
export function CommandBar({ children, actions }: { children: React.ReactNode; actions: React.ReactNode }) {
  const compact = useContext(Compact);
  return (
    <div className="flex items-center gap-3 px-3 py-2 rounded-[10px] bg-[color-mix(in_srgb,var(--color-text)_5%,transparent)]">
      <div className={`sh-cmd flex-1 min-w-0 font-mono text-[var(--color-text)] select-all ${compact ? 'break-all' : '[overflow-wrap:anywhere]'}`}>
        {children}
      </div>
      <span className="flex-none inline-flex items-center gap-3">{actions}</span>
    </div>
  );
}

/** One fact of the facts line: muted words around a semibold value, amber in place when it
 *  needs attention. The value is cut out of the translated sentence at its placeholder, so
 *  each language keeps its own word order. */
export function Fact({ text, value, warn, testId }: { text: string; value: string; warn?: boolean; testId?: string }) {
  const at = text.indexOf(value);
  const before = at >= 0 ? text.slice(0, at) : '';
  const after = at >= 0 ? text.slice(at + value.length) : '';
  return (
    <span data-testid={testId} data-warn={warn || undefined} style={warn ? { color: TONE_VAR.attention } : undefined}>
      {before}<span className={`font-semibold ${warn ? '' : 'text-[var(--color-text-secondary)]'}`}>{at >= 0 ? value : text}</span>{after}
    </span>
  );
}

/** The facts after the state, a dot before each. */
export function Facts({ children, testId }: { children: React.ReactNode[]; testId: string }) {
  const shown = children.filter(Boolean);
  if (!shown.length) return null;
  return (
    <div className="contents" data-testid={testId}>
      {shown.map((f, i) => <span key={i} className={`inline-flex gap-x-1.5 text-small ${muted}`}><span aria-hidden>·</span>{f}</span>)}
    </div>
  );
}

/** The strip of a machine that needs something: one row in a 9% amber tint (red for an
 *  error), its sentence and its action. `testId` names what it is about. */
export function Strip({ tone, testId, children }: { tone: 'attention' | 'error'; testId: string; children: React.ReactNode }) {
  const c = TONE_VAR[tone];
  return (
    <div className="rounded-[10px] px-3 py-2.5 text-body break-words" data-testid="so-attention" data-tone={tone}
      style={{ background: `color-mix(in srgb, ${c} 9%, transparent)` }}>
      <div className="flex flex-col gap-2" data-testid={testId}>{children}</div>
    </div>
  );
}

/** The worse of the strips' tones: what a card's border says. */
export const worse = (tones: Array<'attention' | 'error' | null | undefined | false>): 'attention' | 'error' | null =>
  tones.includes('error') ? 'error' : tones.includes('attention') ? 'attention' : null;

/** One machine, a row that opens in place: its mark, its name, its state with what is known
 *  of it, a strip for each thing it needs; opened, how to reach it, its Brains and every
 *  setting (``drawer``). The same for an EC2 Hive and an SSH machine. */
export function MachineRow({ testId, tone, icon, hue, title, state, facts, strips, attention, open, onToggle, name, toggleTestId, bar, brains, drawer }: {
  testId: string; tone: Tone; icon: string; hue: number; title: React.ReactNode; state: React.ReactNode;
  facts: React.ReactNode; strips: React.ReactNode; attention: 'attention' | 'error' | null;
  open: boolean; onToggle: () => void; name: string; toggleTestId: string;
  bar: React.ReactNode; brains: React.ReactNode; drawer: React.ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div className="sh-mach" data-testid={testId} data-tone={tone} data-attention={attention ?? undefined}>
      <span className="bt-mark" data-hue={hue} aria-hidden><span className="material-symbols-outlined icon-md">{icon}</span></span>
      <div className="sh-mach-main">
        {title}
        <div className="sh-mach-line">{state}{facts}</div>
      </div>
      <button type="button" className="icon-btn-lg" aria-expanded={open} aria-label={t('swarmOut.page.settingsOf', { name })} title={t('swarmOut.page.settingsOf', { name })}
        data-testid={toggleTestId} onClick={onToggle}>
        <span className="material-symbols-outlined icon-md" aria-hidden>{open ? 'expand_less' : 'expand_more'}</span></button>
      {strips && <div className="sh-mach-strips">{strips}</div>}
      {open && <div className="sh-mach-open">{bar}{brains && <div className="sh-mach-brains">{brains}</div>}{drawer}</div>}
    </div>
  );
}

/** A confirmation that may open below the fold (a delete started from a strip opens the
 *  drawer on it): brought into view with the focus on it when it appears. Once it is gone, focus
 *  that was in it goes back to what opened it (a confirmation may stand in its place), else to
 *  its row's own button. */
export function ScrollIn({ testId, children }: { testId: string; children: React.ReactNode }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [from] = useState(() => document.activeElement as HTMLElement | null);
  useEffect(() => {
    const row = ref.current?.closest('.sh-mach');
    ref.current?.scrollIntoView?.({ block: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth' });
    ref.current?.focus({ preventScroll: true });
    const opener = from?.dataset.testid;
    return () => {
      requestAnimationFrame(() => {
        if (document.activeElement && document.activeElement !== document.body) return;
        const again = opener ? row?.querySelector<HTMLElement>(`[data-testid="${opener}"]`) : null;
        (from?.isConnected ? from : again ?? row?.querySelector<HTMLElement>('.icon-btn-lg[aria-expanded]'))?.focus({ preventScroll: true });
      });
    };
  }, [from]);
  return <span ref={ref} tabIndex={-1} className="inline-flex flex-wrap items-center gap-3 outline-none" data-testid={testId}>{children}</span>;
}

/** A machine's settings, a row each. */
export function Drawer({ testId, children }: { testId: string; children: React.ReactNode }) {
  return <div className="text-small flex flex-col gap-3" data-testid={testId}>{children}</div>;
}

/** A strip's first row: its sentence, then its actions at the right (under it when narrow). */
export function StripRow({ text, textTestId, children }: { text: React.ReactNode; textTestId?: string; children?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
      <span className="flex-1 min-w-[min(100%,240px)] text-[var(--color-text)]" data-testid={textTestId}>{text}</span>
      {children && <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1.5">{children}</span>}
    </div>
  );
}
