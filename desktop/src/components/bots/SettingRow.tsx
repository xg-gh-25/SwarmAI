/** SettingRow — one decision about a Bot in its settings: its label (and what it means) left, the
 *  answer right; stacked when narrow. */
import type { ReactNode } from 'react';

export function SettingRow({ label, hint, testid, children }: { label: string; hint?: string; testid?: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[176px_minmax(0,1fr)] gap-6 border-b border-[var(--color-border)] py-4 last:border-b-0 @max-[640px]:grid-cols-1 @max-[640px]:gap-2"
      data-testid={testid}>
      <div className="text-body font-semibold">
        {label}
        {hint && <span className="block text-small font-normal text-[var(--color-text-muted)]">{hint}</span>}
      </div>
      <div className="flex min-w-0 flex-col gap-2">{children}</div>
    </div>
  );
}
