/**
 * navIcons — the left nav's icons: the SwarmAI mark, the stroke icons of the nav entries
 * and the GitHub mark. Inline SVG (no network, one stroke weight), coloured by
 * `currentColor`.
 *
 * @exports SwarmAILogo, NavSvgIcon, NavIconName, GitHubIcon
 */

/** The S-monogram honeycomb (matches assets/swarm-avatar.svg), sized by its parent. */
export function SwarmAILogo() {
  return (
    <span
      className="w-full h-full rounded-md flex items-center justify-center overflow-hidden"
      title="SwarmAI"
      data-testid="swarm-logo"
    >
      <svg viewBox="0 0 200 200" width="100%" height="100%" aria-label="SwarmAI">
        <defs>
          <linearGradient id="swarmHexNav" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" style={{ stopColor: 'var(--color-brand-spark)' }} />
            <stop offset="55%" stopColor="var(--color-status-warning)" />
            <stop offset="100%" stopColor="var(--color-status-warning)" />
          </linearGradient>
        </defs>
        <polygon points="100,30 162,65 162,135 100,170 38,135 38,65" fill="url(#swarmHexNav)" />
        <path
          d="M128 74 C128 60 114 54 100 54 C84 54 73 63 73 76 C73 88 84 92 100 95 C116 98 127 102 127 114 C127 127 115 133 100 133 C86 133 73 127 72 114"
          fill="none"
          style={{ stroke: 'var(--color-brand-ink)' }}
          strokeWidth="15"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </span>
  );
}

export type NavIconName = 'bots' | 'gallery' | 'gear' | 'history' | 'hub' | 'terminal';

/** One nav icon by name. */
export function NavSvgIcon({ name }: { name: NavIconName }) {
  const svgProps = {
    width: 19,
    height: 19,
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 1.75,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
  };

  switch (name) {
    case 'terminal':
      // Terminal — window frame with a `>` prompt caret and command line.
      return (
        <svg {...svgProps} aria-hidden="true">
          <rect x="3" y="4" width="18" height="16" rx="2" ry="2" />
          <polyline points="7 9 10 12 7 15" />
          <line x1="12.5" y1="15" x2="17" y2="15" />
        </svg>
      );
    case 'gear':
      return (
        <svg {...svgProps} aria-hidden="true">
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
        </svg>
      );
    case 'hub':
      // Brain Hub — central node with 3 linked satellites (DDD brains).
      return (
        <svg {...svgProps} aria-hidden="true">
          <circle cx="12" cy="12" r="2.5" />
          <circle cx="12" cy="4" r="1.9" />
          <circle cx="5" cy="18" r="1.9" />
          <circle cx="19" cy="18" r="1.9" />
          <line x1="12" y1="6.5" x2="12" y2="9.5" />
          <line x1="10.3" y1="13.6" x2="6.5" y2="16.4" />
          <line x1="13.7" y1="13.6" x2="17.5" y2="16.4" />
        </svg>
      );
    case 'bots':
      // Bots — a small robot head: an agent that works on its own.
      return (
        <svg {...svgProps} aria-hidden="true">
          <rect x="4" y="8" width="16" height="12" rx="3" />
          <path d="M12 4v4" />
          <circle cx="12" cy="3.5" r="1" />
          <circle cx="9" cy="14" r="1.2" />
          <circle cx="15" cy="14" r="1.2" />
        </svg>
      );
    case 'history':
      // History — clock with a counter-clockwise arrow (past conversations).
      return (
        <svg {...svgProps} aria-hidden="true">
          <path d="M3 3v5h5" />
          <path d="M3.05 13A9 9 0 1 0 6 5.3L3 8" />
          <path d="M12 7v5l4 2" />
        </svg>
      );
    case 'gallery':
      // Artifacts — a 2×2 rounded-grid, echoing the overlay's card-gallery layout
      // (Deliverables/Knowledge/Pipeline/Activity). Four evenly-spaced rounded
      // squares at the NavSvgIcon 19px stroke weight — reads as "a chart of
      // products" and stays visually consistent with the sibling stroke icons
      // (was: name=inventory_2 → material-symbols font-glyph fallback, mismatched).
      return (
        <svg {...svgProps} aria-hidden="true">
          <rect x="3.5" y="3.5" width="7" height="7" rx="1.6" />
          <rect x="13.5" y="3.5" width="7" height="7" rx="1.6" />
          <rect x="3.5" y="13.5" width="7" height="7" rx="1.6" />
          <rect x="13.5" y="13.5" width="7" height="7" rx="1.6" />
        </svg>
      );
  }
}

export function GitHubIcon({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="currentColor"
      xmlns="http://www.w3.org/2000/svg"
    >
      <path d="M12 0C5.374 0 0 5.373 0 12c0 5.302 3.438 9.8 8.207 11.387.599.111.793-.261.793-.577v-2.234c-3.338.726-4.033-1.416-4.033-1.416-.546-1.387-1.333-1.756-1.333-1.756-1.089-.745.083-.729.083-.729 1.205.084 1.839 1.237 1.839 1.237 1.07 1.834 2.807 1.304 3.492.997.107-.775.418-1.305.762-1.604-2.665-.305-5.467-1.334-5.467-5.931 0-1.311.469-2.381 1.236-3.221-.124-.303-.535-1.524.117-3.176 0 0 1.008-.322 3.301 1.23A11.509 11.509 0 0112 5.803c1.02.005 2.047.138 3.006.404 2.291-1.552 3.297-1.23 3.297-1.23.653 1.653.242 2.874.118 3.176.77.84 1.235 1.911 1.235 3.221 0 4.609-2.807 5.624-5.479 5.921.43.372.823 1.102.823 2.222v3.293c0 .319.192.694.801.576C20.566 21.797 24 17.3 24 12c0-6.627-5.373-12-12-12z" />
    </svg>
  );
}
