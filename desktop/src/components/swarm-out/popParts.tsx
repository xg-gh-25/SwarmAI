/**
 * The small parts the run pop-up's columns share: a titled section, and the key a command
 * answers to.
 *
 * @exports PopSection, Kbd, muted, LINK
 */
import type { ReactNode } from 'react';

export const muted = 'text-[var(--color-text-muted)]';
/** A text link that acts in place. */
export const LINK = 'text-body text-[var(--color-status-running)] hover:underline';

export function PopSection({ title, note, action, children, testId }: {
  title: ReactNode; note?: ReactNode; action?: ReactNode; children?: ReactNode; testId?: string;
}) {
  return (
    <section className="min-w-0" data-testid={testId}>
      <h2 className={`m-0 mb-2 flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5 text-small font-semibold ${muted}`}>
        <span>{title}</span>
        {note && <span className="min-w-0 break-words font-normal tabular-nums">{note}</span>}
        {action && <span className="ml-auto font-normal">{action}</span>}
      </h2>
      {children}
    </section>
  );
}

/** Drawn as a key cap: a bare letter next to a label reads as a count (O as 0). */
export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="ml-1 rounded border border-current px-1 font-mono text-meta font-normal opacity-65" data-testid="swarm-out-command-key">{children}</kbd>;
}
