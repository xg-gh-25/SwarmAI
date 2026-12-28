/**
 * Pure text helpers of the file editor (./FileEditorCore).
 *
 * Exports:
 * - `detectLanguage()`   — Maps file extensions to highlight.js language names
 * - `isDirtyState()`     — Checks whether content differs from original
 * - `findAllMatches()`   — Case-insensitive search match computation
 * - `SearchMatch`        — Interface for a single search hit
 */

/**
 * Detect language from file extension for syntax highlighting
 */
export function detectLanguage(fileName: string): string {
  // A name with no dot has no extension — split('.') yields a single element
  // and .pop() would return the whole name, mis-matching a languageMap key
  // (e.g. 'inI' -> 'ini'). Only treat the trailing segment as an extension
  // when a dot actually exists; otherwise fall through to plaintext.
  const parts = fileName.split('.');
  const ext = parts.length > 1 ? (parts.pop() ?? '').toLowerCase() : '';
  const languageMap: Record<string, string> = {
    // JavaScript/TypeScript
    js: 'javascript',
    jsx: 'javascript',
    ts: 'typescript',
    tsx: 'typescript',
    mjs: 'javascript',
    cjs: 'javascript',
    // Python
    py: 'python',
    pyw: 'python',
    // Web
    html: 'html',
    htm: 'html',
    css: 'css',
    scss: 'scss',
    sass: 'scss',
    less: 'less',
    // Data formats
    json: 'json',
    yaml: 'yaml',
    yml: 'yaml',
    xml: 'xml',
    toml: 'ini',
    ini: 'ini',
    // Shell
    sh: 'bash',
    bash: 'bash',
    zsh: 'bash',
    fish: 'bash',
    // Other languages
    go: 'go',
    rs: 'rust',
    java: 'java',
    kt: 'kotlin',
    c: 'c',
    cpp: 'cpp',
    h: 'c',
    hpp: 'cpp',
    rb: 'ruby',
    php: 'php',
    sql: 'sql',
    md: 'markdown',
    markdown: 'markdown',
    // Config files
    dockerfile: 'dockerfile',
    makefile: 'makefile',
    gitignore: 'plaintext',
    env: 'plaintext',
  };

  // Handle special filenames
  const lowerName = fileName.toLowerCase();
  if (lowerName === 'dockerfile') return 'dockerfile';
  if (lowerName === 'makefile') return 'makefile';
  if (lowerName.startsWith('.env')) return 'plaintext';

  if (Object.prototype.hasOwnProperty.call(languageMap, ext)) {
    return languageMap[ext];
  }

  return 'plaintext';
}

/**
 * Check if content has changed from original
 */
export function isDirtyState(content: string, originalContent: string): boolean {
  return content !== originalContent;
}

/** A single search match within the file content. */
export interface SearchMatch {
  /** 0-based line index. */
  lineIndex: number;
  /** Character offset within the line where the match starts. */
  startOffset: number;
  /** Length of the matched text. */
  length: number;
}

/**
 * Find all case-insensitive, non-overlapping occurrences of `query` in `content`.
 * Returns an empty array when `query` is empty.
 */
export function findAllMatches(content: string, query: string): SearchMatch[] {
  if (!query) return [];
  const matches: SearchMatch[] = [];
  const lines = content.split('\n');
  const lowerQuery = query.toLowerCase();
  for (let lineIndex = 0; lineIndex < lines.length; lineIndex++) {
    const lowerLine = lines[lineIndex].toLowerCase();
    let offset = 0;
    while (offset <= lowerLine.length - lowerQuery.length) {
      const idx = lowerLine.indexOf(lowerQuery, offset);
      if (idx === -1) break;
      matches.push({ lineIndex, startOffset: idx, length: lowerQuery.length });
      offset = idx + lowerQuery.length;
    }
  }
  return matches;
}
