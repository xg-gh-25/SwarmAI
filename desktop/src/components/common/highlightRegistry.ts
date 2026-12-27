/**
 * highlightRegistry — the CSS Custom Highlight API, or null where the engine has none: marks
 * painted over text without touching the DOM. Each name is styled by `::highlight(name)` in
 * index.css. Every user of it still works without marks.
 */
interface Registry { set: (name: string, h: Highlight) => unknown; delete: (name: string) => void }

export function highlightRegistry(): { registry: Registry; Highlight: typeof Highlight } | null {
  const registry = (globalThis.CSS as { highlights?: Registry } | undefined)?.highlights;
  const Ctor = (globalThis as { Highlight?: typeof Highlight }).Highlight;
  return registry && Ctor ? { registry, Highlight: Ctor } : null;
}
