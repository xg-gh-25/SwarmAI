/**
 * parts — what the rows of the Settings view are built from, over ../../../look: a machine's row
 * (``MachineRow``), the line of facts on it, the strip that says what it needs, how to reach it,
 * its commands, and a question before one is run.
 *
 * Exports: MachineRow, Facts, RowFact, Strip, StripRow, StateTag, CopyButton, Commands, ScrollIn, worse
 */
import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { copyToClipboard } from '../../../../utils/clipboard';
import { Act, Icon, Open, Tag, type Hue } from '../../../look';
import { machineName, machineRawName } from '../../where';
import type { Tone } from '../../tone';
import { reducedMotion } from '../grow';

const HUE: Record<Tone, Hue> = { ok: 'good', busy: 'run', attention: 'soon', error: 'error', unknown: 'off' };

/** A machine's state in a word. */
export function StateTag({ tone, word, testId }: { tone: Tone; word: string; testId: string }) {
  return <Tag hue={HUE[tone]} data-testid={testId}>{word}</Tag>;
}

/** The copy button of a value, named by *label*; it says "Copied" for a moment once the
 *  clipboard took it. */
export function CopyButton({ value, label, testId }: { value: string; label: string; testId: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  return (
    <>
      <Act small icon={copied ? 'check' : 'content_copy'} aria-label={label} title={label} data-testid={testId}
        onClick={() => void copyToClipboard(value).then((ok) => { if (ok) { setCopied(true); window.setTimeout(() => setCopied(false), 1500); } })} />
      <span className="sh-copied" role="status">{copied && t('swarmOut.setup.copied')}</span>
    </>
  );
}

/** One fact of a row's line, amber in place when it needs attention. */
export function RowFact({ text, warn, testId }: { text: string; warn?: boolean; testId?: string }) {
  return <span data-testid={testId} data-warn={warn || undefined}>{text}</span>;
}

/** The facts under a machine's name, a dot between. */
export function Facts({ children, testId }: { children: ReactNode[]; testId: string }) {
  return <small className="sh-facts" data-testid={testId}>{children.filter(Boolean).map((f, i) => <span key={i}>{f}</span>)}</small>;
}

/** What a machine needs: a bar in its tone, the sentence, and what can be done. `testId` names
 *  what it is about. */
export function Strip({ tone, testId, children }: { tone: 'attention' | 'error'; testId: string; children: ReactNode }) {
  return (
    <div className="sh-strip" data-hue={HUE[tone]} data-testid="so-attention" data-tone={tone}>
      <span className="lk-bar" aria-hidden />
      <div data-testid={testId}>{children}</div>
    </div>
  );
}

/** A strip's sentence, then its actions at the right (under it when narrow). */
export function StripRow({ text, textTestId, children }: { text: ReactNode; textTestId?: string; children?: ReactNode }) {
  return (
    <div className="sh-strip-row">
      <span data-testid={textTestId}>{text}</span>
      {children && <span className="lk-acts">{children}</span>}
    </div>
  );
}

/** The worse of the strips' tones. */
export const worse = (tones: Array<'attention' | 'error' | null | undefined | false>): 'attention' | 'error' | null =>
  tones.includes('error') ? 'error' : tones.includes('attention') ? 'attention' : null;

/** What a machine can be told, as buttons; a question before one of them stands under them. */
export function Commands({ children, asked }: { children: ReactNode; asked?: ReactNode }) {
  return <div className="sh-commands"><div className="lk-acts">{children}</div>{asked}</div>;
}

/** One machine, a row that opens in place: its mark, its name, one line of facts, its state.
 *  What it needs stands under the row in one place, open or not, so a question open there stays as
 *  it is; opened, how to reach it, every setting (`Fact`s of ../../../look) and its commands. The same for an EC2 Hive and an SSH machine. */
export function MachineRow({ testId, tone, icon, hue, machine, state, facts, strips, attention, open, onToggle, toggleTestId, children }: {
  testId: string; tone: Tone; icon: string; hue: Hue; machine: { name: string; alias?: string | null }; state: ReactNode;
  facts: ReactNode; strips: ReactNode; attention: 'attention' | 'error' | null;
  open: boolean; onToggle: () => void; toggleTestId: string; children: ReactNode;
}) {
  return (
    <div className="sh-mach" data-testid={testId} data-tone={tone} data-attention={attention ?? undefined} data-open={open || undefined}>
      <Open open={open} onToggle={onToggle} buttonTestid={toggleTestId}
        row={<>
          <span className="lk-mark sh-mark" data-hue={hue}><Icon n={icon} size="md" /></span>
          <span className="lk-say"><b className="sh-name" title={machineRawName(machine)} data-testid="so-machine-name">{machineName(machine)}</b>{facts}</span>
          {state}
        </>} />
      {strips && <div className="sh-strips">{strips}</div>}
      {open && <div className="lk-body">{children}</div>}
    </div>
  );
}

/** A question before a command is run, which may open below the fold (a delete started from a
 *  strip opens the row on it): brought into view with the focus on it when it appears. Once it is
 *  gone, focus that was in it goes back to what opened it (the question may stand in its place),
 *  else to its row's own button (a click does not focus a button in every browser, so what had
 *  the focus may be no button at all). Escape is its cancel. Its answer may appear right under the
 *  pointer that opened it: a press within ASK_GUARD_MS answers nothing, so a double click never
 *  does (a click from the keyboard has detail 0 and always counts). Named by its *text*, or by
 *  *label* when what it says is more than one sentence (*about*). */
const ASK_GUARD_MS = 500;
export function ScrollIn({ testId, text, label, about, onCancel, children }: {
  testId: string; text?: ReactNode; label?: string; about?: ReactNode; onCancel: () => void; children: ReactNode;
}) {
  const id = useId();
  const ref = useRef<HTMLDivElement>(null);
  const [from] = useState(() => document.activeElement as HTMLElement | null);
  const shown = useRef(0);
  useEffect(() => {
    shown.current = performance.now();
    const row = ref.current?.closest('.sh-mach');
    ref.current?.scrollIntoView?.({ block: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth' });
    ref.current?.focus({ preventScroll: true });
    const opener = from?.dataset.testid;
    return () => {
      requestAnimationFrame(() => {
        if (document.activeElement && document.activeElement !== document.body) return;
        const again = opener ? row?.querySelector<HTMLElement>(`[data-testid="${opener}"]`) : null;
        (from?.isConnected && from.matches('button') ? from : again ?? row?.querySelector<HTMLElement>('.lk-row[aria-expanded]'))?.focus({ preventScroll: true });
      });
    };
  }, [from]);
  return (
    <div ref={ref} tabIndex={-1} role="group" aria-labelledby={text ? id : undefined} aria-label={label} className="sh-ask" data-testid={testId}
      onClickCapture={(e) => { if (e.detail > 0 && performance.now() - shown.current < ASK_GUARD_MS) { e.preventDefault(); e.stopPropagation(); } }}
      onKeyDown={(e) => { if (e.key === 'Escape') { e.preventDefault(); onCancel(); } }}>
      {text && <p id={id}>{text}</p>}{about}<div className="lk-acts">{children}</div>
    </div>
  );
}
