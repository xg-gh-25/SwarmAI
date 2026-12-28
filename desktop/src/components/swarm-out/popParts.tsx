/**
 * The small parts a run's columns share: a titled section (../look Section; one with no mark
 * stands at the side), a figure of added and deleted lines, and the key a box answers to.
 *
 * @exports PopSection, Lines, Kbd, muted
 */
import type { ReactNode } from 'react';
import { Section, type Hue } from '../look';

export const muted = 'text-[var(--color-text-muted)]';

export function PopSection({ title, icon, hue, count, note, action, children, testId }: {
  title: ReactNode; icon?: string; hue?: Hue; count?: number;
  /** said beside the name: where it comes from, how much of it there is */
  note?: ReactNode; action?: ReactNode; children?: ReactNode; testId?: string;
}) {
  return (
    <section className="rp-sec" data-testid={testId}>
      <Section title={title} icon={icon} hue={hue} count={count}>
        {note && <span className="rp-aside">{note}</span>}
        {action && <span className="rp-do">{action}</span>}
      </Section>
      {children}
    </section>
  );
}

/** "+8 −1"; a file whose lines are not counted (a picture) says "?". */
export function Lines({ added, deleted }: { added: number | null | undefined; deleted: number | null | undefined }) {
  return <span className="rp-lines"><span data-side="added">+{added ?? '?'}</span> <span data-side="deleted">−{deleted ?? '?'}</span></span>;
}

/** Drawn as a key cap: a bare letter next to a label reads as a count (O as 0). */
export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="rp-key" data-testid="swarm-out-command-key">{children}</kbd>;
}
