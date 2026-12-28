/**
 * Segs — a choice of a few on the look's track, of values that need not be text (a time range in
 * days, null for all of it); of words alone it is ../../places/kit Kinds.
 *
 * Exports: Segs
 */
export function Segs<T extends string | number | null>({ options, value, onChange, testId, label }: {
  options: { value: T; label: string }[]; value: T; onChange: (v: T) => void; testId: string; label?: string;
}) {
  return (
    <div className="lk-seg" role="group" aria-label={label} data-testid={testId}>
      {options.map((o) => (
        <button key={String(o.value)} type="button" aria-pressed={value === o.value} data-testid={`${testId}-${o.value ?? 'all'}`} onClick={() => onChange(o.value)}>{o.label}</button>
      ))}
    </div>
  );
}
