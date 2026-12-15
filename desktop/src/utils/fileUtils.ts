/**
 * Shared file-display utilities for icon selection, coloring, and git status badges.
 *
 * These functions were extracted from `TreeNodeRow.tsx` so they can be reused
 * across the Workspace Explorer and the FileEditorModal without creating a
 * component-level dependency between the two.
 *
 * Key exports:
 * - `fileTypeBadge(name)`    — the file-type badge (label + colour) `<FileTypeIcon>` draws
 * - `gitStatusColor(status)` — CSS variable for git-status text/icon color
 * - `gitStatusBadge(status)` — Short badge descriptor (label, color, bg) for git status
 */

import type { GitStatus } from '../types';

/* ------------------------------------------------------------------ */
/*  Git status helpers                                                 */
/* ------------------------------------------------------------------ */

/** Map git status to the CSS variable name for text/icon color. */
export function gitStatusColor(status?: GitStatus): string | undefined {
  if (!status) return undefined;
  const map: Record<GitStatus, string> = {
    added: 'var(--color-git-added)',
    modified: 'var(--color-git-modified)',
    deleted: 'var(--color-git-deleted)',
    renamed: 'var(--color-git-renamed)',
    untracked: 'var(--color-git-untracked)',
    conflicting: 'var(--color-git-conflicting)',
    ignored: 'var(--color-git-ignored)',
  };
  return map[status];
}

/** Map git status to a short badge label (like VS Code / Kiro). */
export function gitStatusBadge(status?: GitStatus): { label: string; color: string; bg: string } | null {
  if (!status) return null;
  const badges: Record<GitStatus, { label: string; color: string; bg: string }> = {
    added:       { label: 'A', color: 'var(--color-git-added)',       bg: 'var(--color-git-badge-added-bg)' },
    modified:    { label: 'M', color: 'var(--color-git-modified)',    bg: 'var(--color-git-badge-modified-bg)' },
    deleted:     { label: 'D', color: 'var(--color-git-deleted)',     bg: 'var(--color-git-badge-deleted-bg)' },
    renamed:     { label: 'R', color: 'var(--color-git-renamed)',     bg: 'var(--color-git-badge-renamed-bg)' },
    untracked:   { label: 'U', color: 'var(--color-git-untracked)',   bg: 'var(--color-git-badge-untracked-bg)' },
    conflicting: { label: 'C', color: 'var(--color-git-conflicting)', bg: 'var(--color-git-badge-conflicting-bg)' },
    ignored:     { label: 'I', color: 'var(--color-git-ignored)',     bg: 'var(--color-git-badge-ignored-bg, transparent)' },
  };
  return badges[status];
}

/* ------------------------------------------------------------------ */
/*  File icon helpers                                                  */
/* ------------------------------------------------------------------ */

/** A file's extension (lower case, no dot), or '' when it has none. A leading
 *  dot alone (`.env`) counts as the extension. */
function extOf(name: string): string {
  const base = name.replace(/\\/g, '/').split('/').pop() ?? '';
  const i = base.lastIndexOf('.');
  return i < 0 ? '' : base.slice(i + 1).toLowerCase();
}

const BADGE_LABEL: Record<string, string> = {
  md: 'MD', mdx: 'MD', markdown: 'MD',
  ts: 'TS', tsx: 'TS', mts: 'TS', cts: 'TS',
  js: 'JS', jsx: 'JS', mjs: 'JS', cjs: 'JS',
  py: 'PY', ipynb: 'NB', json: '{}', jsonl: '{}', mmd: 'MMD', mermaid: 'MMD',
  yaml: 'YML', yml: 'YML', toml: 'TML', ini: 'INI', env: 'ENV',
  css: 'CSS', scss: 'CSS', html: 'HTM', htm: 'HTM', xml: 'XML',
  svg: 'SVG', png: 'IMG', jpg: 'IMG', jpeg: 'IMG', gif: 'IMG', webp: 'IMG', bmp: 'IMG', ico: 'IMG',
  pdf: 'PDF', sh: 'SH', bash: 'SH', zsh: 'SH',
  txt: 'TXT', log: 'LOG', lock: 'LCK', csv: 'CSV',
  doc: 'DOC', docx: 'DOC', xls: 'XLS', xlsx: 'XLS', ppt: 'PPT', pptx: 'PPT',
  zip: 'ZIP', tar: 'ZIP', gz: 'ZIP', rar: 'ZIP', '7z': 'ZIP',
  rs: 'RS', go: 'GO', java: 'JV', kt: 'KT', swift: 'SW', rb: 'RB', sql: 'SQL',
};

/** Extensionless names that still have a known type. */
const NAMED: Record<string, string> = { dockerfile: 'DK', makefile: 'MK' };

/** Colour per badge label; every value is an existing theme token. */
const BADGE_COLOR: Record<string, string> = {
  MD: 'var(--color-icon-markdown)', TS: 'var(--color-icon-typescript)',
  JS: 'var(--color-icon-javascript)', PY: 'var(--color-icon-python)', NB: 'var(--color-icon-html)',
  MMD: 'var(--color-icon-markdown)',
  '{}': 'var(--color-icon-javascript)', CSS: 'var(--color-icon-css)',
  HTM: 'var(--color-icon-html)', XML: 'var(--color-icon-html)',
  SVG: 'var(--color-icon-image)', IMG: 'var(--color-icon-image)',
  YML: 'var(--color-icon-image)', TML: 'var(--color-icon-image)',
  PDF: 'var(--color-status-error)', PPT: 'var(--color-status-warning)',
  CSV: 'var(--color-status-success)', XLS: 'var(--color-status-success)',
  SH: 'var(--color-status-success)', DOC: 'var(--color-icon-typescript)',
  DK: 'var(--color-icon-typescript)', RS: 'var(--color-icon-html)',
  GO: 'var(--color-icon-typescript)',
};

/**
 * The file-type badge every file row in the app shows (XG 2026-10-23, option A):
 * a short label plus its colour. Known types have their own label (MD, TS, {} …);
 * an unknown extension shows its first 3 letters; an extensionless name its first
 * 3 letters (Dockerfile → DK, Makefile → MK). Rendered by `<FileTypeIcon>`.
 */
export function fileTypeBadge(name: string): { label: string; color: string } {
  const ext = extOf(name);
  const base = (name.replace(/\\/g, '/').split('/').pop() ?? '').toLowerCase();
  const label = ext
    ? (BADGE_LABEL[ext] ?? ext.slice(0, 3).toUpperCase())
    : (NAMED[base] ?? (base.slice(0, 3).toUpperCase() || '?'));
  return { label, color: BADGE_COLOR[label] ?? 'var(--color-icon-default)' };
}
